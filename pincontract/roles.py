"""引脚角色判定：电源轨 / 保留脚 / 可自由分配的 GPIO。

判定只依赖两项硬证据：引脚自身的名称（来自器件库符号）和它挂的网络名
（来自官方制造网表）。不做"猜"。分不清就落到 unknown，让上层明说没判出来，
而不是塞一个看起来合理的角色。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .pinnames import stem as pin_stem
from .pinnames import variants as pin_variants

# 电源/地网络名：先按语义，再按 isGlobal 兜底。
_RAIL_RE = re.compile(
    r"^(?:[ADP]?GND|AGND|DGND|PGND|EARTH|VSS[A-Z0-9_]*"
    r"|V(?:CC|DD|BAT|BUS|SYS|IN|OUT|REF|MOTOR|SERVO|LED)[A-Z0-9_]*"
    r"|[+-]?\d+V\d*|[+-]\d+V\d*|VBUS|VUSB|VIN|VBAT|VREF[A-Z0-9_]*"
    r"|POWER|PWR[A-Z0-9_]*)$",
    re.IGNORECASE,
)

# 引脚名里出现这些词，说明它由芯片内部固定功能占用，固件不能当普通 GPIO 用。
_RESERVED_PIN_RE = re.compile(
    r"^(?:"
    r"GND|AGND|DGND|PGND|EP|EPAD|PAD|THERMAL|"
    r"VDD[A-Z0-9_]*|VCC[A-Z0-9_]*|VSS[A-Z0-9_]*|VBAT|VBUS|VIN|VREF[A-Z0-9_]*|"
    r"AVDD[A-Z0-9_]*|DVDD[A-Z0-9_]*|IOVDD|VDDIO[A-Z0-9_]*|"
    r"EN|ENABLE|RST|RESET|NRST|CHIP_PU|CHIP_EN|"
    r"BOOT|BOOT0|BOOT1|STRAP[A-Z0-9_]*|"
    r"XTAL[A-Z0-9_]*|XIN|XOUT|OSC[A-Z0-9_]*|CLKIN|CLKOUT|"
    r"SWDIO|SWCLK|SWO|JTAG[A-Z0-9_]*|TCK|TMS|TDI|TDO|TRST|"
    r"USB[A-Z0-9_]*|D\+|D-|DM|DP|"
    r"NC|DNU"
    r")$",
    re.IGNORECASE,
)

# 名称里带这些关键词，说明是已由芯片固定外设占用的脚（UART0/下载口/USB 等）。
_RESERVED_NET_RE = re.compile(
    r"^(?:"
    r"CHIP_PU|EN|RST|RESET|NRST|BOOT|BOOT0|"
    r"UART0?_(?:TX|RX)|TXD0|RXD0|U0TXD|U0RXD|"
    r"USB_(?:D\+|D-|DP|DM)|USBDP|USBDM|"
    r"SWD(?:IO|CLK)|TCK|TMS"
    r")$",
    re.IGNORECASE,
)

# 固定外设网络：和 EN/BOOT 那类不一样。UART0_TX / USB_D- / SWDIO 是芯片
# 自己挪不动的脚，就算符号脚名写成通用 IO（PA9、IO4），固件也不能把它当普通
# GPIO 推挽；而 EN/BOOT 往往是板上另一颗芯片的使能脚接到了普通 GPIO 上，
# 那种在 io_like 时要放行。评审同时要求这两件事，拆两个表才都满足。
_RESERVED_NET_PERIPHERAL_RE = re.compile(
    r"^(?:"
    r"UART0?_(?:TX|RX)|TXD0|RXD0|U0TXD|U0RXD|"
    r"USB_(?:D\+|D-|DP|DM)|USBDP|USBDM|"
    r"SWD(?:IO|CLK)|TCK|TMS"
    r")$",
    re.IGNORECASE,
)

_PASSIVE_PREFIXES = {"R", "C", "L", "FB", "D", "LED", "TVS", "F", "Y", "X", "Q", "DZ"}

# 名称词分级（第十轮收口，别再堆关键词打地鼠）：
# 强词只放"具体芯片型号系列"，命中即真 MCU；通用词降为弱词，只做辅助。
# 关键修正：裸 "msp430" 不能当强词——MSP430-JTAG-14 烧录排针名字里就有它。
# 真 MSP430 芯片型号都带 G/F/E 系列字母（MSP430G2231、MSP430F5529），
# 用 msp430g/msp430f/msp430e 精确命中，和排针的 "MSP430-JTAG" 区分开。
_MCU_STRONG_HINTS = (
    "esp32", "esp8266", "stm32", "at32", "ch32", "gd32", "apm32", "n32",
    "rp2040", "rp2350", "nrf52", "nrf53",
    "attiny", "atmega", "msp430g", "msp430f", "msp430e",
    "pic10", "pic12", "pic16", "pic18", "pic24", "pic32",
)
# 弱词：只做辅助线索，不单独定主控，也不能压过名称里的连接器辅助词。
_MCU_WEAK_HINTS = ("mcu", "soc", "cpu", "单片机", "msp430", "avr", "pic")

_ROLE_POWER = "power"
_ROLE_GROUND = "ground"
_ROLE_RESERVED = "reserved"
_ROLE_GPIO = "gpio"
_ROLE_SPARE = "spare"
_ROLE_UNKNOWN = "unknown"

# 脚名长得像 MCU 的通用 IO：没接信号时它就是"空着的可用脚"，
# 不是"禁止改动"，两者对固件工程师的意义完全相反。
_GPIO_NAME_RE = re.compile(
    r"^(?:IO\d{1,2}|GPIO\d{1,2}|GP\d{1,2}|P[A-K]\d{1,2}|P\d\.\d{1,2})$", re.IGNORECASE
)


# 连接器/排针/烧录座先排除，再做名称匹配。
# 教训（第七、八轮）：靠堆关键词认主控，每加一个家族词（avr、msp430、GPn）
# 就会误伤一批名字里带同样词的连接器。连接器有更硬的反向证据——位号前缀、
# componentType、封装、名称里的 Header/JTAG/Breakout——先看这些，再看名称。
# P 不在排除列表：PIC10F200 常被标成 P1，按位号前缀排会把真 MCU 误杀。
# 排针/连接器靠 componentType / footprint / name 排除，比位号前缀可靠。
_CONNECTOR_REF_PREFIXES = {"J", "CN", "CON", "TP", "SWD"}
_CONNECTOR_TYPE_RE = re.compile(
    r"connector|header|socket|receptacle|plug|terminal|testpoint", re.IGNORECASE
)
_CONNECTOR_FOOTPRINT_RE = re.compile(
    r"pin[_-]?header|socket[_-]?(?:strip|header)|conn[_-]|jst|terminalblock|testpoint", re.IGNORECASE
)
_CONNECTOR_NAME_RE = re.compile(
    r"jtag|isp|breakout|header|connector|conn[_-]|排针|烧录|下载|debugger|programmer|swd"
    r"|gpio[_-]?\d+$|^part(?:[_-]?\d+)?$",
    re.IGNORECASE,
)


def _is_connector_like(component) -> bool:
    """位号/器件类型/封装/名称任一明确指向连接器，就当它不是主控。"""
    if component.ref_prefix in _CONNECTOR_REF_PREFIXES:
        return True
    if _CONNECTOR_TYPE_RE.search(component.component_type or ""):
        return True
    if _CONNECTOR_FOOTPRINT_RE.search(component.footprint or ""):
        return True
    return False


@dataclass(frozen=True)
class PinRole:
    role: str
    reason: str

    @property
    def assignable(self) -> bool:
        return self.role == _ROLE_GPIO

    @property
    def spare(self) -> bool:
        """空闲可用脚：本身是 GPIO，但这版板子上没接东西。"""
        return self.role == _ROLE_SPARE


def is_rail_net(net: str | None, is_global: bool = False) -> bool:
    if not net:
        return False
    if _RAIL_RE.match(net.strip()):
        return True
    return is_global and bool(re.search(r"gnd|vcc|vdd|vss|vbat|vbus", net, re.IGNORECASE))


def is_power_net(net: str | None, is_global: bool = False) -> bool:
    if not net:
        return False
    n = net.strip()
    if re.fullmatch(r"[ADP]?GND|AGND|DGND|PGND|VSS[A-Z0-9_]*", n, re.IGNORECASE):
        return False
    return is_rail_net(n, is_global)


def is_ground_net(net: str | None, is_global: bool = False) -> bool:
    if not net:
        return False
    return bool(re.fullmatch(r"[ADP]?GND|AGND|DGND|PGND|EARTH|VSS[A-Z0-9_]*", net.strip(), re.IGNORECASE))


def classify_pin(pin_name: str, pin_number: str, net: str | None, net_is_global: bool) -> PinRole:
    """给定一只脚，返回它的角色和不许改的理由。"""
    name = (pin_name or "").strip()
    net_s = (net or "").strip()

    if is_ground_net(net_s, net_is_global):
        return PinRole(_ROLE_GROUND, f"网络 {net_s} 是地")
    if is_power_net(net_s, net_is_global):
        return PinRole(_ROLE_POWER, f"网络 {net_s} 是电源轨")

    # 符号脚名常带功能后缀（PA13_SWDIO、PA6/ADC12_IN6），逐个候选段试保留词表：
    # 只看整名会把这类脚漏判成普通 GPIO，固件就敢往 SWD 脚上推挽输出。
    for candidate in pin_variants(name):
        m = _RESERVED_PIN_RE.match(candidate)
        if m:
            return PinRole(_ROLE_RESERVED, f"脚名 {name} 属芯片固定功能（{m.group(0)}）")

    # 网络名只在"脚名本身不像通用 IO"时才作保留依据。
    # 反例（评审实测）：IO4 接了一颗稳压器的 EN 脚，网络名是 EN，
    # 但 IO4 是彻头彻尾的普通 GPIO，把它判成 LOCKED 会让固件永远不敢用这只脚。
    # 判断"脚名像不像通用 IO"用整名与首段两种口径，PA5_SPI1_SCK 也算通用 IO。
    # 固定外设网络无视脚名，先判。
    periph = _RESERVED_NET_PERIPHERAL_RE.match(net_s)
    if periph:
        return PinRole(_ROLE_RESERVED, f"网络 {net_s} 属芯片固定外设（{periph.group(0)}）")
    io_like = bool(_GPIO_NAME_RE.match(name) or _GPIO_NAME_RE.match(pin_stem(name)))
    if not io_like:
        m = _RESERVED_NET_RE.match(net_s)
        if m:
            return PinRole(_ROLE_RESERVED, f"网络 {net_s} 属固定外设/下载口（{m.group(0)}）")

    if not net_s:
        # 空脚判定同理：PA5_SPI1_SCK 没接东西时仍是可派活的通用 IO，
        # 裸端口名是第一段，用 pin_stem() 取。
        if _GPIO_NAME_RE.match(name) or _GPIO_NAME_RE.match(pin_stem(name)):
            return PinRole(_ROLE_SPARE, f"脚名 {name} 是通用 IO，当前未接信号（空闲可用）")
        return PinRole(_ROLE_UNKNOWN, "脚未接任何网络（网表未给 net），脚名也不像通用 IO")

    return PinRole(_ROLE_GPIO, f"接在信号网络 {net_s} 上")


def is_mcu(component) -> bool:
    # 判据优先级（第九轮重写，别再堆关键词军备竞赛）：
    # 1) componentType / 封装 / 位号前缀明确是连接器、排针、烧录座 → 直接否（硬证据）；
    # 2) MCU 家族词命中类型/名称/封装 → 是（家族词优先于名称里的 jtag/debug 这类辅助词，
    #    ESP32-JTAG-Debug 这种带调试名的真 MCU 才不被误杀；DIP-28_Socket 封装不再单独否）；
    # 3) 上面都没命中，名称里的连接器词（jtag/breakout/isp/...）才作否的辅助证据。
    if _is_connector_like(component):
        return False
    name_l = (component.name or "").lower()
    blob = f"{component.component_type} {component.name} {component.footprint}".lower()
    # 强词（具体型号系列）命中 → 真 MCU，优先于名称里的 jtag/debug 辅助词。
    # 用具体型号词而非裸 msp430，是为了不让 MSP430-JTAG-14 这种排针靠家族词翻案。
    if any(h in blob for h in _MCU_STRONG_HINTS):
        return True
    # 名称里的连接器词是辅助否证据：没有强词撑腰时才否。
    # MSP430-JTAG-14 没有 msp430g/f/e 强词，落到 jtag 这里被正确否掉。
    if _CONNECTOR_NAME_RE.search(component.name or ""):
        return False
    # 弱词（mcu/soc/cpu/裸 msp430/avr/pic）只做辅助：配合多脚或端口脚名才认主控，
    # 单独出现不足以定主控，避免排针靠一个通用词混进来。
    weak = any(h in blob for h in _MCU_WEAK_HINTS)
    fp = (component.footprint or "").lower()
    ctype = (component.component_type or "").lower()
    # 占位符名（={Manufacturer Part} 这类未解析值）：名称不能当身份，
    # 但"真实封装（非排针/测试点）+ 多脚"仍是可信的 MCU 线索——
    # 原始 sch read 的 STM32 常是这个形态，不能因名字是占位符就 NO_CONTROLLER。
    placeholder = name_l.startswith('={')
    has_real_fp = bool(fp) and not _CONNECTOR_FOOTPRINT_RE.search(fp) and not _CONNECTOR_TYPE_RE.search(ctype)
    # 多引脚 + 名字里带 IO/GPIO 命名的脚，也是 MCU 的强线索
    # GPn 是 Microchip PIC 的 GPIO 命名，Pn.m 是 TI MSP430 的端口命名，
    # 两种都不是 P[A-K]n 那一套，得单列，否则小脚数 MCU 会被当排针漏掉。
    io_like = sum(
        1 for p in component.pins
        if re.match(r"^(?:IO|GPIO|GP\d|P[A-K]\d{1,2}\b|P\d\.\d|PA\d)", p.name, re.IGNORECASE)
    )
    pin_count = len(component.pins)
    if placeholder:
        # 放宽：占位符 + 真实 IC 封装 + 足够多脚 → 认主控。
        return has_real_fp and pin_count >= 20
    # 身份门槛：类型/名称/封装全空、纯脚名（X1 part）不能凭 GP0 认主控。
    identity = f"{component.component_type or ''} {component.name or ''} {component.footprint or ''}".strip()
    if not identity:
        return False
    if io_like >= 4 and io_like * 2 >= pin_count:
        return True
    # 弱词兜底：名字/类型里写了 mcu/soc/cpu 这类通用词，加上真实封装或多脚，
    # 也能认主控（脚名可能是纯数字，走不到 io_like 分支）。但弱词单独不算数，
    # 必须配 fp/ctype 身份，避免排针靠一个通用词混进来。
    if weak and (fp or ctype) and pin_count >= 8:
        return True
    return pin_count >= 20 and io_like >= 6


def is_passive(component) -> bool:
    return component.ref_prefix in _PASSIVE_PREFIXES