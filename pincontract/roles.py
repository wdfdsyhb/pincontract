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
# 第十八轮补两件事：
#   1) 认得出小数电压（3.3V / 5.0V / 1.8V）、字母后缀（3V3A）和 GNDA / AVCC 这类
#      带前缀或后缀的地与模拟电源。原来这些全被当成普通信号，接在上面的脚判成 gpio。
#   2) 反过来，"名字里带电源词"不等于"是电源轨"。VBAT_SENSE / PWR_EN / VDD_ADC
#      语义是采样、使能、模拟输入，把它们当电源轨会让接在上面的 GPIO 静默消失，
#      固件写了对应宏反而报 NET_NOT_IN_SCHEMATIC；而规则表自己的 directionHints
#      还把 VBAT_SENSE 标成模拟输入，前后自相矛盾（评审实测）。
_RAIL_SIGNAL_SUFFIX = re.compile(
    r"(?:_|^)(?:SENSE|SENSING|EN|ENABLE|MON|MONITOR|ADC|FB|DIV|PG|PGOOD|FAULT"
    r"|CTRL|GATE|ALERT|TRIM)$",
    re.IGNORECASE,
)

_RAIL_RE = re.compile(
    r"^(?:[ADP]?GND[A-Z]?|EARTH|VSS[A-Z0-9_]*"
    r"|A?V(?:CC|DD|BAT|BUS|SYS|IN|OUT|REF|MOTOR|SERVO|LED)[A-Z0-9_]*"
    r"|[+-]?\d+(?:\.\d+)?V\d*(?:_[A-Z0-9]+)*[A-Z]?"
    r"|BAT"
    r"|VBUS|VUSB|VIN|VBAT|VREF[A-Z0-9_]*"
    r"|POWER|PWR[A-Z0-9_]*)$",
    re.IGNORECASE,
)

# 地网络单独一张表：GND / AGND / DGND / PGND / GNDA / EARTH / VSS*
_GROUND_RE = re.compile(r"^(?:[ADP]?GND[A-Z]?|EARTH|VSS[A-Z0-9_]*)$", re.IGNORECASE)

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
    "attiny", "atmega", "at90",
    # 8051 家族：STC（国内高校最常见）、AT89、以及沁恒的 8051 线。
    # 只认带数字的型号，裸 "stc" 会误伤名字里带这三个字母的其它器件。
    "stc8", "stc12", "stc15", "stc89", "at89",
    # TI 的 ARM 线（MSP432 / CC13xx）与 Silicon Labs 的 Cortex-M（EFM32/EFR32）。
    # 这两家在国内工程里不少，但符号脚名是 PA5 这种通用形态，靠脚名认不出主控，
    # 只能靠型号前缀。
    "msp432", "cc13", "cc26", "efm32", "efr32",
    # 瑞萨 RA 系列：R7FA4M1AB3CFM 这种型号前缀是 r7fa，
    # 也有工程直接写 RA4M1 / RA6M5。
    "r7fa", "ra4m1", "ra4m2", "ra6m",
    "msp430g", "msp430f", "msp430e",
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
    r"^(?:IO\d{1,2}|GPIO\d{1,2}|GP\d{1,2}|P[A-K]\d{1,2}|P\d{3,4}|P\d\.\d{1,2})$",
    re.IGNORECASE,
)


def is_io_pin_name(name: str) -> bool:
    """脚名是否是通用 IO（整名或任一前缀段）。

    真实器件库把功能后缀写进脚名：PB0_SPI1_SCK、PC0_USART1_TX。
    只拿整名去套 _GPIO_NAME_RE，PB/PC/PD 这些带下划线的一个都认不出——
    第四处漏网的正则（前三次在 contract.firmware_pin / reserved_reason /
    classify_pin 修过，is_mcu 这里没跟上），后果是主控被判成排针，
    gen 直接 NO_CONTROLLER，pcbcheck 的主控换脚检测也跟着降级。
    """
    for cand in pin_variants(name):
        if _GPIO_NAME_RE.match(cand):
            return True
    return False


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
    r"pin[_-]?header|socket[_-]?(?:strip|header)|conn[_-]|jst|terminalblock|testpoint"
    r"|molex|dupont|\bxh\b|\bph\d|\bzh\d|\bght\b",
    re.IGNORECASE
)
_CONNECTOR_NAME_RE = re.compile(
    r"jtag|isp|breakout|header|connector|conn[_-]|排针|烧录|下载|debugger|programmer|swd"
    r"|gpio[_-]?\d+$|^part(?:[_-]?\d+)?$",
    re.IGNORECASE,
)

# 名字本身就是"排针/占位符描述"：不管脚名长什么样都不算主控（硬证据）。
# 第十一轮收口——真芯片不会叫 part / GPIO-6 / xxx-Header 这种名字。
_PLACEHOLDER_OR_HEADER_NAME_RE = re.compile(
    r"^(?:part|component|none|unknown|元件|未命名)(?:[_-]?\d+)?$"
    r"|^gpio[_-]?\d+$"
    r"|.*[_-](?:header|breakout|socket)$",
    re.IGNORECASE,
)


# 开发板 / 评估板：整块板把 MCU 引到排针上，在原理图里是一颗"器件"，
# 脚名是排针序号（1、2、3…），没有 IO 语义。名字带这些型号特征 + 无 IO 脚名
# 说明它是板子不是芯片（第十二轮）。真芯片靠 IO 脚名这条硬证据先进第 3/4 级，
# 不会走到这里；ESP32-S3-WROOM-1 这类模块脚名是 IO0…，同样先进硬证据。
_DEV_BOARD_NAME_RE = re.compile(
    r"(?:^|[_\-\s])(?:dk|devkit[a-z]?|dev[_\-\s]?board|nucleo|discovery|launchpad"
    r"|eval(?:uation)?|evb|board|kit|pico)(?:$|[_\-\s\d])"
    r"|^pico(?:$|[_\-\s])"
    r"|^arduino|^micro:?bit|^beagle|^raspberry|^jetson|^teensy",
    re.IGNORECASE,
)


# 调试器/烧录器：ST-Link、J-Link、CMSIS-DAP、DAPLink、ULINK、PICkit、ESP-Prog，
# 以及 TC20xx 家族 / Tag-Connect / SWD 这类探针座与压接排线（第十四、十五轮补）。
# 这些是"把 MCU 引到排针上再转 USB"的小板，名字里常带 STM32 / CMSIS 这类强词
# （第十三轮）。它们和开发板一样是整板引排针，但名字不含 board/kit 那类词，
# 单独列一张表。
_DEBUGGER_NAME_RE = re.compile(
    r"st[_-]?link|j[_-]?link|cmsis[_-]?dap|\bdap\b|daplink|ulink|pickit"
    r"|esp[_-]?prog|wch[_-]?link|openocd|jtagice|\bprobe\b|debugger|programmer"
    r"|\btc[_-]?20\d0\b|tag[_-]?connect|\bswd\b|\bcmsis\b|\bjt(?:ag)?[_-]?swd\b"
    r"|\bicdi\b|\bcti\b|\bcortex[_-]?debug\b",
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
    n = net.strip()
    # 采样/使能/反馈类网络先排除：名字里有 VBAT、VDD、PWR 不代表它供电。
    if _RAIL_SIGNAL_SUFFIX.search(n):
        return False
    if _RAIL_RE.match(n):
        return True
    # 全局网络名里含 vcc/vdd/vss/vbat/vbus 才兜底成电源轨。
    # 原来这里连 gnd 也算，于是 MY_GND_PLANE 这种自定义地会被判成"电源"：
    # is_ground_net 认不出（_GROUND_RE 只收标准写法）、is_rail_net 又收下，
    # 接在上面的脚被标成 power 而不是 ground，固件写宏还会被当电源轨跳过。
    return is_global and bool(re.search(r"vcc|vdd|vss|vbat|vbus", n, re.IGNORECASE))


def is_power_net(net: str | None, is_global: bool = False) -> bool:
    if not net:
        return False
    if is_ground_net(net, is_global):
        return False
    return is_rail_net(net, is_global)


def is_ground_net(net: str | None, is_global: bool = False) -> bool:
    if not net:
        return False
    n = net.strip()
    if _RAIL_SIGNAL_SUFFIX.search(n):
        return False
    if _GROUND_RE.match(n):
        return True
    # 全局网络里的自定义地（MY_GND_PLANE / GND_PLANE_2）按词边界认地。
    # 不加这条，它会掉进 is_rail_net 的兜底被当成电源轨，角色判反。
    return is_global and bool(re.search(r"(?:^|_)GND(?:_|$)", n, re.IGNORECASE))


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
    """判断这颗器件是不是主控。

    判据按「证据硬度」排序，名称词只做辅助（第十一轮收口）：
    1) 反向硬证据：位号前缀 / componentType / 封装明确是连接器、排针、烧录座 → 否；
    2) 名字本身就是排针或占位符描述（part、GPIO-6、xxx-Header）→ 否；
    3) 正向硬证据 A：IO 命名的脚占多数（IO0 / PA5 / GP0 / P1.0 这类）→ 是。
       排针脚名是纯数字序号，进不了这一条；占位符 + 真实封装 + IO 脚名也进得来，
       所以不再靠「脚数 ≥ 20」卡小脚数 MCU；
    4) 正向硬证据 B：真实 IC 封装 + ≥20 脚 + 至少 2 个 IO 脚名 → 是；
    2b) 调试器/烧录器硬否：名字是 ST-Link / CMSIS-DAP / J-Link / DAPLink /
        ULINK / PICkit / ESP-Prog 这类，且一个 IO 语义脚名都没有 → 否。
        名字里的 STM32/CMSIS 是它伺候谁，不是它自己是谁；
    5) 开发板/评估板硬否：名字是整板型号（nRF52-DK、ESP32-DevKitC、Pico、
       Nucleo、LaunchPad…）且一个 IO 语义脚名都没有 → 否。排在硬证据之后，
       所以「开发板名字 + IO 脚名」的板上芯片仍判是；
    6) 名称强词（esp32/stm32/attiny/... 具体型号系列）：纯数字脚名 + 少脚 +
       名字里还有 jtag/isp 这类调试词时判否（STM32-JTAG-14 这种排针），否则判是；
    7) 名称连接器辅助词（jtag/isp/breakout/...）→ 否；
    8) 弱词（mcu/soc/cpu/裸 msp430）配真实封装 + ≥8 脚 → 是。
    """
    # 1) 反向硬证据
    if _is_connector_like(component):
        return False

    name = (component.name or "").strip()
    fp = (component.footprint or "").lower()
    ctype = (component.component_type or "").lower()
    blob = f"{component.component_type} {component.name} {component.footprint}".lower()
    pin_count = len(component.pins)

    # 2) 名字本身就是排针/占位符描述
    if _PLACEHOLDER_OR_HEADER_NAME_RE.match(name):
        return False

    # 2b) 名字是调试器/烧录器：整板引排针，一个 IO 语义脚名都没有 → 否。
    # 名字里的 STM32/CMSIS 是它"伺候谁"，不是它自己是谁（第十三轮）。
    # 真芯片若脚名是 IO0/PA5，io_like 会 >0，走不到这条。
    #
    # GPn 是 Microchip PIC 的 GPIO 命名，Pn.m 是 TI MSP430 的端口命名，
    # 两种都不是 P[A-K]n 那一套，得单列，否则小脚数 MCU 会被当排针漏掉。
    io_like = sum(1 for p in component.pins if is_io_pin_name(p.name))
    if io_like == 0 and _DEBUGGER_NAME_RE.search(name):
        return False

    has_real_fp = (
        bool(fp)
        and not _CONNECTOR_FOOTPRINT_RE.search(fp)
        and not _CONNECTOR_TYPE_RE.search(ctype)
    )

    # 3) 正向硬证据 A：IO 命名脚占多数（不看脚数门槛，小脚数 MCU 也能进）
    if io_like >= 4 and io_like * 2 >= pin_count:
        return True

    # 4) 正向硬证据 B：真实 IC 封装 + 多脚 + 至少两个 IO 脚名
    if has_real_fp and pin_count >= 20 and io_like >= 2:
        return True

    # 5) 开发板/评估板硬否：名字是整板型号 + 一个 IO 语义脚名都没有 → 否。
    # 排在硬证据 A/B 之后，所以脚名带 IO 的真模块/真芯片不会被这条误杀。
    if io_like == 0 and _DEV_BOARD_NAME_RE.search(name):
        return False

    # 6) 名称强词（辅助）：纯数字脚名 + 少脚 + 名字带调试/排针词 → 是排针
    if any(h in blob for h in _MCU_STRONG_HINTS):
        if io_like == 0 and pin_count <= 20 and _CONNECTOR_NAME_RE.search(name):
            return False
        return True

    # 7) 名称连接器辅助词
    if _CONNECTOR_NAME_RE.search(name):
        return False

    # 8) 弱词兜底：必须配真实身份，避免排针靠一个通用词混进来
    weak = any(h in blob for h in _MCU_WEAK_HINTS)
    if weak and (fp or ctype) and pin_count >= 8:
        return True

    return False


def is_passive(component) -> bool:
    return component.ref_prefix in _PASSIVE_PREFIXES