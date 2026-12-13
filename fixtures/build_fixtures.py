"""生成测试快照（fixtures/*.json）。

字段严格照 easyeda CLI 1.25.2 的 sch read 真实输出形状写，
所以这些文件可以直接和真机导出的快照互换，测试用例不需要改。

跑法：python fixtures/build_fixtures.py
（产物已提交到仓库，这个脚本只是让 fixture 可复现、可审阅）
"""

from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).parent

GND = "GND"
V3 = "+3V3"


def pin(number, name, net):
    return {"number": str(number), "name": name, "net": net}


def comp(designator, ctype, name, footprint, pins, supplier="", uid=None):
    return {
        "designator": designator,
        "primitiveId": "prim-" + designator,
        "componentType": ctype,
        "name": name,
        "uniqueId": uid or ("uid-" + designator),
        "footprint": footprint,
        "supplierId": supplier,
        "x": 0.0,
        "y": 0.0,
        "pins": pins,
    }


def finalize(components, floating_extra=()):
    """从每个脚的 net 反推 nets[]，和真机输出的关系保持一致。"""
    by_net = {}
    floating = []
    for c in components:
        for p in c["pins"]:
            if p["net"]:
                by_net.setdefault(p["net"], []).append(c["designator"] + "." + p["number"])
            else:
                floating.append(c["designator"] + "." + p["number"])
    globals_ = {GND, V3}
    nets = [
        {
            "net": n,
            "pins": sorted(keys),
            "degree": len(keys),
            "isGlobal": n in globals_,
        }
        for n, keys in sorted(by_net.items())
    ]
    return {
        "result": {
            "components": components,
            "componentCount": len(components),
            "nets": nets,
            "netCount": len(nets),
            "floatingPins": sorted(floating) + list(floating_extra),
            "floatingPinCount": len(floating) + len(floating_extra),
            "netlistAvailable": True,
            "check": {"errors": 0, "warnings": 0, "items": []},
        }
    }


def esp32s3(designator="U1", led_pad=4, button_pad=5, sda_pad=8, scl_pad=9):
    """ESP32-S3-WROOM-1 模块，只保留用到的脚（脚号按模块焊盘顺序）。

    led_pad 等参数是"焊盘号"，脚名固定按模块实际定义（焊盘 4 = IO4，焊盘 7 = IO7）。
    换焊盘就等于换 IO，这正是"硬件改版后固件没跟上"要说的事。
    """
    nets = {
        led_pad: "LED_CTRL",
        button_pad: "BUTTON",
        sda_pad: "I2C_SDA",
        scl_pad: "I2C_SCL",
    }
    pins = [
        pin(1, "GND", GND),
        pin(2, "3V3", V3),
        pin(3, "EN", "EN"),
        pin(4, "IO4", nets.get(4)),
        pin(5, "IO5", nets.get(5)),
        pin(6, "IO6", None),
        pin(7, "IO7", nets.get(7)),
        pin(8, "IO8", nets.get(8)),
        pin(9, "IO9", nets.get(9)),
        pin(10, "IO10", None),
        pin(11, "IO11", None),
        pin(12, "IO12", None),
        pin(13, "IO13", None),
        pin(14, "IO14", None),
        pin(15, "IO15", None),
        pin(16, "IO16", None),
        pin(17, "IO17", None),
        pin(18, "IO18", None),
        pin(19, "IO19", "USB_D-"),
        pin(20, "IO20", "USB_D+"),
        pin(21, "IO0", "BOOT"),
        pin(22, "IO2", None),
        pin(23, "IO3", None),
        pin(24, "IO45", None),
        pin(25, "IO46", None),
        pin(26, "IO47", None),
        pin(27, "IO48", None),
        pin(28, "TXD0", "UART0_TX"),
        pin(29, "RXD0", "UART0_RX"),
        pin(30, "GND", GND),
        pin(31, "EP", GND),
    ]
    return comp(
        designator,
        "part",
        "ESP32-S3-WROOM-1-N8R8",
        "RF_Module:ESP32-S3-WROOM-1",
        pins,
        supplier="C2913203",
    )


LED_CIRCUIT = [
    comp("R1", "part", "1k", "Resistor_SMD:R_0603", [pin(1, "1", "LED_CTRL"), pin(2, "2", "LED_A")]),
    comp("D1", "part", "LED_Red", "LED_SMD:LED_0603", [pin(1, "A", "LED_A"), pin(2, "K", GND)]),
]

BUTTON_CIRCUIT = [
    comp("SW1", "part", "SW_Push", "Button_Switch_SMD:SW_SPST", [pin(1, "1", "BUTTON"), pin(2, "2", GND)]),
    comp("R2", "part", "10k", "Resistor_SMD:R_0603", [pin(1, "1", V3), pin(2, "2", "BUTTON")]),
]

SENSOR = comp(
    "U2",
    "part",
    "SHT40",
    "Sensor:SHT40",
    [pin(1, "VDD", V3), pin(2, "GND", GND), pin(3, "SDA", "I2C_SDA"), pin(4, "SCL", "I2C_SCL")],
    supplier="C2989901",
)

CASE1 = finalize([esp32s3()] + LED_CIRCUIT + BUTTON_CIRCUIT + [SENSOR])

# case2：同一块板，硬件把 LED 从 IO4 挪到了 IO7（原理图已改，固件没跟上）
CASE2 = finalize([esp32s3(led_pad=7)] + LED_CIRCUIT + BUTTON_CIRCUIT + [SENSOR])

# case3：双主控共用同一条总线（真实会出事的形态）
MCU_B = comp(
    "U3",
    "part",
    "STM32F103C8T6",
    "Package_QFP:LQFP-48",
    [
        pin(1, "VBAT", V3),
        pin(2, "PC13", "LED_CTRL"),
        pin(3, "PA0", "BUTTON"),
        pin(4, "PA9", "UART0_TX"),
        pin(5, "PA10", "UART0_RX"),
        pin(6, "NRST", "NRST"),
        pin(7, "VSS", GND),
        pin(8, "PA2", "I2C_SDA"),
        pin(9, "PA3", "I2C_SCL"),
        pin(10, "PB0", None),
    ],
    supplier="C8734",
)
CASE3 = finalize([esp32s3()] + LED_CIRCUIT + BUTTON_CIRCUIT + [SENSOR, MCU_B])

CASE3_MUTED = json.loads(json.dumps(CASE3))
CASE3_MUTED["result"]["netlistAvailable"] = False
CASE3_MUTED["result"]["netlistError"] = "schematic netlist not generated (page has unresolved symbols)"
for c in CASE3_MUTED["result"]["components"]:
    for p in c["pins"]:
        p["net"] = None
CASE3_MUTED["result"]["nets"] = []
CASE3_MUTED["result"]["netCount"] = 0
CASE3_MUTED["result"]["floatingPins"] = [
    c["designator"] + "." + p["number"]
    for c in CASE3_MUTED["result"]["components"]
    for p in c["pins"]
]


def write(name, doc):
    path = HERE / name
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(name + ": " + str(path.stat().st_size) + " bytes")


# case4：同一块 case2 的图，PCB 只导了一半网表（真机事故形态）。
# - LED_CTRL 板上只剩 U1.7，R1.1 那根线丢了 → 成员不一致
# - BUTTON 整条网络没导进板 → 图有板无
# - SENSE_PAD 板上多出来（测试点，板上才有的网络）→ 板有图无
def pcb_nets_like_schematic(nets, drop=()):
    """照抄图侧网络（同名同成员），按需删除整条网。"""
    out = []
    for n in nets:
        if n["net"] in drop:
            continue
        out.append({"net": n["net"], "pins": list(n["pins"]), "degree": len(n["pins"])})
    return out

# PCB 侧网络：以图侧为底本 —— 删 BUTTON、LED_CTRL 丢 R1.1、加 SENSE_PAD 测试点
_case4_pcb = pcb_nets_like_schematic(CASE2["result"]["nets"], drop={"BUTTON"})
_case4_pcb.append({"net": "SENSE_PAD", "pins": ["TP1.1"], "degree": 1})
for _n in _case4_pcb:
    if _n["net"] == "LED_CTRL":
        _n["pins"] = [p for p in _n["pins"] if not p.startswith("R1.")]
        _n["degree"] = len(_n["pins"])

CASE4_PCB = json.loads(json.dumps(CASE2))
CASE4_PCB["result"]["pcb"] = {
    "available": True,
    "boardName": "esp32s3-demo-board",
    "nets": _case4_pcb,
}

# case5：STM32F103C8T6 主控，脚名是 ST 官方 P 端口记法，喂 --family stm32 --hal 输出 HAL 宏。
# PA13/PA14 接 SWD 排针（保留脚，验证"接了网但被规则拦下"），NRST 悬空（复位脚）。
def stm32f103(designator="U1"):
    pins = [
        pin(1, "VBAT", V3),
        pin(2, "PA5", "LED_CTRL"),
        pin(3, "PB0", "BUTTON"),
        pin(4, "PB6", "I2C_SCL"),
        pin(5, "PB7", "I2C_SDA"),
        pin(6, "PA9", "UART0_TX"),
        pin(7, "PA10", "UART0_RX"),
        pin(8, "PA13", "SWDIO"),
        pin(9, "PA14", "SWCLK"),
        pin(10, "NRST", None),
        pin(11, "VSS", GND),
        pin(12, "PB1", None),
    ]
    return comp(designator, "part", "STM32F103C8T6", "Package_QFP:LQFP-48", pins, supplier="C8734")

CASE5 = finalize([stm32f103()] + LED_CIRCUIT + BUTTON_CIRCUIT + [SENSOR])


# case6：真实器件库的脚名写法。
# ST / 雅特力 / 沁恒的符号几乎都把多功能脚的备选功能写进脚名——PA5_SPI1_SCK、
# PA6/ADC12_IN6、PA13_SWDIO。这类脚名用严格锚定的 ^P([A-K])(\d{1,2})$ 一条也匹配不上，
# 整个工具会退化成「全未解析」。本用例锁住归一化行为：能识出端口号，
# 能识出 SWD 保留脚，能识出裸端口名的空闲脚。
def stm32f103_suffix(designator="U1"):
    pins = [
        pin(1, "VBAT", V3),
        pin(2, "PA5_SPI1_SCK", "LED_CTRL"),
        pin(3, "PB0/ADC12_IN8", "BUTTON"),
        pin(4, "PB6/I2C1_SCL", "I2C_SCL"),
        pin(5, "PB7/I2C1_SDA", "I2C_SDA"),
        pin(6, "PA9/USART1_TX", "UART0_TX"),
        pin(7, "PA10/USART1_RX", "UART0_RX"),
        pin(8, "PA13_SWDIO", "SWDIO"),
        pin(9, "PA14/JTCK-SWCLK", "SWCLK"),
        pin(10, "NRST", None),
        pin(11, "VSS", GND),
        pin(12, "PB1", None),
    ]
    return comp(designator, "part", "STM32F103C8T6", "Package_QFP:LQFP-48", pins, supplier="C8734")

CASE6 = finalize([stm32f103_suffix()] + LED_CIRCUIT + BUTTON_CIRCUIT + [SENSOR])


# case7：nRF52840。Zephyr 工程里引脚不写 P0.04，写 NRF_GPIO_PIN_MAP(0, 4)
# 或 NRF_PIN(0, 5)；同一只脚还有 P0.4 / P0.04 两种写法混着用。
# 本用例锁住三件事：映射函数能解开、两种补位写法能对上、_norm 比较一致。
def nrf52840(designator="U1"):
    pins = [
        pin(1, "VDD", V3),
        pin(2, "P0.04", "LED_CTRL"),
        pin(3, "P0.05", "BUTTON"),
        pin(4, "P0.26", "I2C_SDA"),
        pin(5, "P0.27", "I2C_SCL"),
        pin(6, "SWDIO", "SWDIO"),
        pin(7, "SWDCLK", "SWCLK"),
        pin(8, "VSS", GND),
    ]
    return comp(designator, "part", "nRF52840-QIAA", "Package_DFN_QFN:QFN-73", pins, supplier="C190794")


CASE7 = finalize([nrf52840()] + LED_CIRCUIT + BUTTON_CIRCUIT + [SENSOR])


# case8：8051（STC89C52）。脚名就是 P1.0 / P3.2 这种口.位写法，
# 固件侧对应 sbit LED = P1^0;（Keil C51 的位声明）。
# 本用例同时验证主控识别：STC 系列要能被认成 MCU，否则整张图没有主控。
def stc89c52(designator="U1"):
    pins = [
        pin(1, "P1.0", "LED_CTRL"),
        pin(2, "P3.2", "BUTTON"),
        pin(3, "P2.3", "BUZZER"),
        pin(4, "P0.7", "RELAY"),
        pin(5, "VCC", V3),
        pin(6, "GND", GND),
    ]
    return comp(designator, "part", "STC89C52RC", "Package_DIP:DIP-40_W15.24mm", pins, supplier="C14018")


CASE8 = finalize([stc89c52()] + LED_CIRCUIT + BUTTON_CIRCUIT)


# case9：瑞萨 RA4M1（FSP）。FSP 里引脚不写 P004，写 BSP_IO_PORT_00_PIN_04；
# 符号库与 RA 手册写 P004 / P100。两种写法必须归一成同一只脚，
# 否则整个 RA 工程一个脚都对不上。
def renesas_ra4m1(designator="U1"):
    pins = [
        pin(1, "VCC", V3),
        pin(2, "P004", "LED_CTRL"),
        pin(3, "P005", "BUTTON"),
        pin(4, "P100", "I2C_SDA"),
        pin(5, "P101", "I2C_SCL"),
        pin(6, "P108", "UART0_TX"),
        pin(7, "P109", "UART0_RX"),
        pin(8, "MD", None),
        pin(9, "VSS", GND),
    ]
    return comp(designator, "part", "R7FA4M1AB3CFM", "Package_QFP:LQFP-64", pins, supplier="C2934202")


CASE9 = finalize([renesas_ra4m1()] + LED_CIRCUIT + BUTTON_CIRCUIT + [SENSOR])


def pic18f45k22(designator="U1"):
    """Microchip PIC18：符号脚名是 RA2 / RB3 这种「端口字母 + 脚号」。

    与 STM32 的 PA2 长得像但不是一个体系（PIC 的 A 是 PORTA，STM32 的 A 是 GPIOA），
    所以归一形态用 RA2，不折成 PA2。
    """
    pins = [
        pin(1, "MCLR", None),
        pin(11, "VDD", V3),
        pin(12, "VSS", GND),
        pin(5, "RB3", "LED_CTRL"),
        pin(6, "RA2", "BUTTON"),
        pin(18, "RC3", "I2C_SCL"),
        pin(23, "RC4", "I2C_SDA"),
        pin(24, "RC5", None),
    ]
    return comp(designator, "part", "PIC18F45K22-I/PT", "Package_QFP:TQFP-44", pins, supplier="C504228")


CASE10 = finalize([pic18f45k22()] + LED_CIRCUIT + BUTTON_CIRCUIT + [SENSOR])

if __name__ == "__main__":
    write("case1-esp32s3-clean.json", CASE1)
    write("case2-esp32s3-repin.json", CASE2)
    write("case3-multi-controller.json", CASE3)
    write("case3-netlist-muted.json", CASE3_MUTED)
    write("case4-pcb-drift.json", CASE4_PCB)
    write("case5-stm32f103.json", CASE5)
    write("case6-suffix-pins.json", CASE6)
    write("case7-nrf52840.json", CASE7)
    write("case8-stc89.json", CASE8)
    write("case9-renesas-ra4m1.json", CASE9)
    write("case10-pic18f45k22.json", CASE10)
