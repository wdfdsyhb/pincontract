"""主控判定全量夹具矩阵：第 1–12 轮所有 is_mcu 场景收在一张表里。

配套 tests/test_round10_regression.py（第 6–11 轮）。两张表合起来是动
is_mcu 之前必须跑过的完整夹具集：先跑这里，再跑那张。

为什么要有这张表：第 1–5 轮的主控用例散在 test_pincontract.py /
test_robustness.py / test_review_round2.py 里，混在契约、PCB 对账、
写回安全的断言中间。每轮改词表只跑新加的几条，老场景靠运气不退化。
这轮把它们抽成纯判定表，一行一个器件，失败时 subTest 直接报是哪一行。

表格式：(标签, 位号, componentType, footprint, name, 脚名列表, 期望)。
脚名列表里 NUM 表示"纯数字序号脚"（排针特征），IO0/PA5/P1.0 是 IO 命名脚
（芯片特征）。两者混排时按实际脚名判。
"""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.roles import is_mcu  # noqa: E402

RULES = RuleSet.load(ROOT / "fixtures" / "pin-rules.json")

NUM = "N"  # 纯数字序号脚：1、2、3…

IO6 = ["IO0", "IO1", "IO2", "IO3", "IO4", "IO5"]
GPIO6 = ["GP0", "GP1", "GP2", "GP3", "GP4", "GND"]
PORT8 = ["P1.0", "P1.1", "P1.2", "P1.3", "P2.0", "P2.1", "VCC", "GND"]
ESP32_MODULE = ["GND", "3V3", "EN", "IO4", "IO5", "IO6", "IO7", "IO8",
                "IO9", "IO10", "IO11", "IO12", "IO13", "IO14", "IO15"]
STM32_12 = ["VBAT", "PA5", "PB0", "PB6", "PB7", "PA9",
            "PA10", "PA11", "PA12", "PC13", "PC14", "PC15"]

# 开发板：整块板引到排针，脚名是序号。三种马甲都要挡住。
DEV_BOARDS = [
    ("nRF52-DK", "nRF52-DK"),
    ("ESP32-DevKitC", "ESP32-DevKitC"),
    ("ESP32-DevKitM", "ESP32-DevKitM"),
    ("Pico", "Pico"),
    ("RP2040-Pico", "RP2040-Pico"),
    ("STM32-Nucleo", "STM32-Nucleo-F103"),
    ("STM32-Discovery", "STM32F4-Discovery"),
    ("MSP-EXP430-LaunchPad", "MSP-EXP430-LaunchPad"),
    ("Arduino-Uno", "Arduino-Uno"),
]

# 调试器/烧录器：把 MCU 引到排针再转 USB 的小板，名字常带 STM32/CMSIS 强词。
# 这些名字里没有 board/kit 那类词，靠单独的调试器表挡（第十三轮）。
DEBUGGERS = [
    ("STM32-ST-Link", "STM32-ST-Link"),
    ("CMSIS-DAP-STM32", "CMSIS-DAP-STM32"),
    ("J-Link-STM32", "J-Link-STM32"),
    ("DAPLink-STM32", "DAPLink-STM32"),
    ("PICkit3-STM32", "PICkit3-STM32"),
    ("ULINK2-STM32", "ULINK2-STM32"),
    ("ST-Link", "ST-Link"),
    ("ST-Link-V3", "ST-Link-V3"),
    ("CMSIS-DAP", "CMSIS-DAP"),
    ("ESP-Prog", "ESP-Prog"),
    # 第 14 轮：probe 关键词补齐（probe 早就在正则里，但表里没有实例）
    ("STM32-Probe", "STM32-Probe"),
    ("CMSIS-Probe", "CMSIS-Probe"),
    ("ST-Link-Probe", "ST-Link-Probe"),
]

# 探针座 / 压接排线（第 14 轮）：Tag-Connect、SWD 排线，加 TC20xx 家族。
# 它们本身只是"焊盘/弹簧针 → 排线"的转接件，名字里照样能带 STM32。
# 和调试器区别在于名字不含 link/dap/prog，靠 tc20x0 家族 / tag-connect / swd 挡住。
#
# 第 15 轮：原来只收 TC2050 一个型号，TC2030 / TC2070 漏了。TC 系列是同一家的
# 弹簧针座，型号按针距和针数排（TC2030 是 6 针 1.27mm，TC2050 是 10 针 1.27mm，
# TC2070 是 10 针 2.54mm），逐型号列是列不完的，改按 tc20\d0 家族前缀匹配。
PROBES = [
    # Tag-Connect / SWD 排线
    ("Tag-Connect-STM32", "Tag-Connect-STM32"),
    ("Tag-Connect-6", "Tag-Connect-6"),
    ("SWD-10", "SWD-10"),
    ("SWD-20", "SWD-20"),
    ("J-Link-SWD", "J-Link-SWD"),
    ("CMSIS-DAP-SWD", "CMSIS-DAP-SWD"),
    # TC20xx 家族：13 轮只写死了 tc2050，14 轮补型号、15 轮改家族前缀
    ("TC2050", "TC2050"),
    ("TC2050-STM32", "TC2050-STM32"),
    ("TC2050-ARM20", "TC2050-ARM20"),
    ("TC2030", "TC2030"),
    ("TC2030-STM32", "TC2030-STM32"),
    ("TC2030-CTX-STM32", "TC2030-CTX-STM32"),
    ("TC2030-IDC", "TC2030-IDC"),
    ("TC2070", "TC2070"),
    ("TC2070-STM32", "TC2070-STM32"),
    ("TC2070-XK", "TC2070-XK"),
]


def mk(desig, ctype, fp, name, pin_names):
    """按脚名规格造一份单器件快照。NUM 展开成 1..k 的序号脚。"""
    pins = []
    idx = 0
    for spec in pin_names:
        idx += 1
        pins.append({"number": str(idx),
                     "name": str(idx) if spec == NUM else spec,
                     "net": None})
    doc = {"result": {
        "netlistAvailable": True,
        "components": [{"designator": desig, "primitiveId": "mx",
                        "componentType": ctype, "name": name,
                        "footprint": fp, "pins": pins}],
        "nets": [],
    }}
    return parse_snapshot(doc).components[0]


class ControllerMatrixTest(unittest.TestCase):
    """一行一个器件。期望 True = 主控，False = 不是主控。"""

    # ── 真 MCU：第 1–5 轮的 case1/case5 器件 + 各家族小脚数 ──────────────
    REAL_MCU = [
        # 第 1–2 轮：case1 的 ESP32-S3 模块（脚名 IO4…，硬证据 A 进）
        ("case1 ESP32-S3-WROOM-1-N8R8", "U1", "part",
         "RF_Module:ESP32-S3-WROOM-1", "ESP32-S3-WROOM-1-N8R8", ESP32_MODULE),
        # 第 3 轮：case5 的 STM32（12 脚，LQFP-48，硬证据 A 进）
        ("case5 STM32F103C8T6 12 脚", "U1", "part",
         "Package_QFP:LQFP-48", "STM32F103C8T6", STM32_12),
        # 第 3 轮：case6 带功能后缀脚名（PA5_SPI1_SCK 这种）
        ("case6 STM32 带后缀脚名", "U1", "part", "Package_QFP:LQFP-48",
         "STM32F103C8T6",
         ["VBAT", "PA5_SPI1_SCK", "PB0/ADC12_IN8", "PB6/I2C1_SCL",
          "PB7/I2C1_SDA", "PA9/USART1_TX", "PA10/USART1_RX",
          "PC13", "PC14", "PC15", "PD0", "PD1"]),
        # 第 6 轮：小脚数各家族
        ("ATtiny85 SOP-8", "U1", "IC", "SOP-8", "ATtiny85",
         ["PB0", "PB1", "PB2", "PB3", "PB4", "PB5", "VCC", "GND"]),
        ("PIC10F200 SOT-23-6", "P1", "IC", "SOT-23-6", "PIC10F200",
         ["GP0", "GP1", "GP2", "GP3", "VDD", "GND"]),
        ("MSP430G2231 DIP-14", "U1", "IC", "DIP-14", "MSP430G2231", PORT8),
        ("nRF52840 QFN-48", "U1", "IC", "QFN-48", "nRF52840", PORT8),
        ("RP2040 QFN-56", "U1", "IC", "QFN-56", "RP2040",
         ["GP0", "GP1", "GP2", "GP3", "GP4", "GP5", "GP6", "GP7"]),
        # 第 10 轮：占位符 + 真实封装 + IO 脚名
        ("占位符 + LQFP-48 + 12 脚", "U1", "IC", "LQFP-48",
         "={Manufacturer Part}", STM32_12),
        # 第 11 轮：占位符不再卡 20 脚门槛
        ("占位符 + SOP-8 + 8 脚", "U1", "IC", "SOP-8",
         "={Manufacturer Part}",
         ["PB0", "PB1", "PB2", "PB3", "PB4", "PB5", "GND", "VCC"]),
        # 第 9/11 轮：名字带调试词的真芯片，靠 IO 脚名保
        ("ESP32-JTAG-Debug QFN-48", "U1", "IC", "QFN-48",
         "ESP32-JTAG-Debug", IO6),
        ("MSP430-JTAG-MCU LQFP-64", "U1", "IC", "LQFP-64",
         "MSP430-JTAG-MCU", PORT8),
        ("ATmega-JTAG-MCU TQFP-32", "U1", "IC", "TQFP-32",
         "ATmega-JTAG-MCU", ["PD0", "PD1", "PD2", "PD3",
                             "PB0", "PB1", "VCC", "GND"]),
        # 第 9 轮：DIP-28_Socket 封装的真 ATmega
        ("ATmega328P DIP-28_Socket", "U1", "IC", "DIP-28_Socket",
         "ATmega328P", ["PD0", "PD1", "PD2", "PD3", "PD4", "PD5",
                        "VCC", "GND"]),
    ]

    # ── 不是主控：排针 / 连接器 / 开发板 / 无源 / 板级芯片 ──────────────
    NOT_MCU = [
        # 第 1–2 轮：case1 的板级器件（传感器、电阻、LED、按键）
        ("SHT40 传感器", "U2", "part", "Sensor:SHT40", "SHT40",
         ["VDD", "GND", "SDA", "SCL"]),
        ("1k 电阻", "R1", "part", "Resistor_SMD:R_0603", "1k", [NUM, NUM]),
        ("LED_Red", "D1", "part", "LED_SMD:LED_0603", "LED_Red", ["A", "K"]),
        ("SW_Push 按键", "SW1", "part", "Button_Switch_SMD:SW_SPST",
         "SW_Push", [NUM, NUM]),
        ("AMS1117 稳压器", "U3", "part", "Package_TO_SOT_SMD:SOT-223-3",
         "AMS1117-3.3", ["GND", "VOUT", "VIN"]),
        # 第 7 轮：AVR-ISP-6 烧录排针（J 前缀 + Connector + PinHeader）
        ("AVR-ISP-6 烧录排针", "J3", "Connector", "PinHeader_2x03",
         "AVR-ISP-6", [NUM] * 6),
        # 第 8 轮：四种马甲各靠一条反向证据挡住
        ("MSP430-JTAG-14 类型 Connector", "J8", "Connector", "DIP-14",
         "MSP430-JTAG-14", [NUM] * 8),
        ("ESP32-Debug 封装 PinHeader", "J6", "IC", "PinHeader_1x06",
         "ESP32-Debug", [NUM] * 6),
        ("ESP32-Debug 位号 TP1", "TP1", "IC", "DIP-6", "ESP32-Debug",
         [NUM] * 6),
        ("XH-6 JST 封装", "X2", "", "JST-XH-6", "XH-6", [NUM] * 6),
        # 第 9 轮：名字就是占位符/排针描述
        ("名字 part", "X1", "", "", "part", GPIO6),
        ("名字 GPIO-6", "U2", "IC", "", "GPIO-6", IO6),
        ("名字 GPIO-Breakout-6", "J6", "Connector", "PinHeader_1x06",
         "GPIO-Breakout-6", GPIO6),
        # 第 10 轮：强词 + 排针特征
        ("MSP430-JTAG-14 无封装", "U8", "IC", "", "MSP430-JTAG-14",
         [NUM] * 8),
        ("MSP430-JTAG-14 无类型无封装", "U8", "", "", "MSP430-JTAG-14",
         [NUM] * 8),
        ("MSP430-JTAG-14 DIP-14", "P8", "IC", "DIP-14", "MSP430-JTAG-14",
         [NUM] * 8),
        # 第 11 轮：强词压不过排针特征
        ("STM32-JTAG-14 无封装", "U8", "IC", "", "STM32-JTAG-14",
         [NUM] * 14),
        ("STM32-JTAG-14 DIP-14", "U8", "IC", "DIP-14", "STM32-JTAG-14",
         [NUM] * 14),
        ("STM32-SWD-20 无封装", "U8", "IC", "", "STM32-SWD-20", [NUM] * 20),
    ]

    # 第 12 轮：开发板排针（part + XH + 纯数字脚，三条硬证据全缺）
    NOT_MCU += [("开发板 " + tag, "U9", "part", "XH", name, [NUM] * 14)
                for tag, name in DEV_BOARDS]

    # 第 13 轮：调试器/烧录器（名字带 STM32/CMSIS 强词，同样是排针马甲）
    NOT_MCU += [("调试器 " + tag, "U9", "part", "XH", name, [NUM] * 10)
                for tag, name in DEBUGGERS]

    # 第 14 轮：探针座 / 压接排线。封装给 DIP-10（不是连接器系列），
    # 这样第 1 级封装否决不生效，考的就是名字判据本身。
    NOT_MCU += [("探针座 " + tag, "U10", "part", "DIP-10", name, [NUM] * 10)
                for tag, name in PROBES]

    def test_real_mcus_recognized(self):
        for tag, desig, ctype, fp, name, pins in self.REAL_MCU:
            with self.subTest(case=tag):
                self.assertTrue(is_mcu(mk(desig, ctype, fp, name, pins)), tag)

    def test_non_mcus_rejected(self):
        for tag, desig, ctype, fp, name, pins in self.NOT_MCU:
            with self.subTest(case=tag):
                self.assertFalse(is_mcu(mk(desig, ctype, fp, name, pins)), tag)

    def test_dev_board_with_io_pins_is_mcu(self):
        """开发板名字 + IO 命名脚 = 板上那颗芯片本身，不是整板。

        第 12 轮的开发板硬否排在硬证据 A/B 之后，所以脚名带 IO 的不受影响。
        """
        for tag, name in DEV_BOARDS:
            with self.subTest(case=tag):
                self.assertTrue(is_mcu(mk("U1", "part", "LQFP-48", name, IO6)), tag)

    def test_dev_board_and_real_mcu_coexist_no_multi(self):
        """开发板排针与真 MCU 同板：只能认一个主控，不报 MULTI。"""
        for tag, name in DEV_BOARDS:
            with self.subTest(case=tag):
                u1_nets = {6: "SWDIO", 7: "SWCLK"}
                u9_nets = {3: "SWDIO", 4: "SWCLK"}
                comps = [
                    {"designator": "U1", "primitiveId": "a",
                     "componentType": "part", "name": "STM32F103C8T6",
                     "footprint": "Package_QFP:LQFP-48",
                     "pins": [{"number": str(i + 1), "name": n, "net": u1_nets.get(i + 1)}
                              for i, n in enumerate(STM32_12)]},
                    {"designator": "U9", "primitiveId": "b",
                     "componentType": "part", "name": name, "footprint": "XH",
                     "pins": [{"number": str(i + 1), "name": str(i + 1),
                               "net": u9_nets.get(i + 1)} for i in range(14)]},
                ]
                nets = [
                    {"net": "SWDIO", "pins": ["U1.6", "U9.3"], "degree": 2,
                     "isGlobal": False},
                    {"net": "SWCLK", "pins": ["U1.7", "U9.4"], "degree": 2,
                     "isGlobal": False},
                ]
                snap = parse_snapshot({"result": {
                    "netlistAvailable": True, "components": comps, "nets": nets}})
                con = build_contract(snap, RULES)
                self.assertEqual([c.designator for c in con.controllers], ["U1"], tag)
                self.assertFalse(
                    any(i.code == "MULTI_CONTROLLER_PIN_ON_NET" for i in con.issues),
                    tag)


    def test_debugger_with_io_pins_is_mcu(self):
        """调试器名字 + IO 命名脚 = 名字里的芯片型号本身，不是整板。

        判据排在硬证据之后，所以脚名带 IO 的不受影响。封装要用真实 IC
        封装：XH 本身是连接器系列，第 1 级就会否掉（见下一条）。
        """
        for tag, name in DEBUGGERS:
            with self.subTest(case=tag):
                self.assertTrue(
                    is_mcu(mk("U1", "part", "LQFP-48", name, IO6)), tag)

    def test_connector_footprint_vetoes_before_name(self):
        """封装是连接器系列（XH/JST/PinHeader）时，名字再像芯片也否。

        第十三轮补的 XH 系列：XH 是 JST 的线对板连接器，不是芯片封装。
        真实工程里不会给 MCU 选 XH 封装，所以这里判否是对的。
        """
        for tag, name in DEBUGGERS + DEV_BOARDS:
            with self.subTest(case=tag):
                self.assertFalse(
                    is_mcu(mk("U1", "part", "XH", name, IO6)), tag)

    def test_tc20xx_family_matched_by_prefix(self):
        """TC20xx 家族按前缀匹配，不是逐型号写死。

        第 15 轮：原来正则里只有 tc2050，TC2030 / TC2070 漏判。这里用没进
        PROBES 表的型号（TC2010 / TC2090）验证家族前缀真的在起作用 —— 如果
        哪天有人把正则改回逐型号硬编码，这两条会先红。
        """
        # 真实型号末位都是数字（TC2010/TC2030/TC2050/TC2070），带字母的
        # TC20X0 不是型号，不在家族里 —— 边界留在正则的 \d 上，不额外放宽。
        for model in ("TC2010", "TC2090"):
            with self.subTest(model=model):
                name = model + "-STM32"
                self.assertFalse(
                    is_mcu(mk("U11", "part", "DIP-10", name, [NUM] * 10)), name)
    def test_probe_with_io_pins_is_mcu(self):
        """探针座名字 + IO 命名脚 = 名字里的芯片型号本身，不是整板。

        与调试器同一条判据：io_like > 0 时名字判断一律不生效。
        """
        for tag, name in PROBES:
            with self.subTest(case=tag):
                self.assertTrue(
                    is_mcu(mk("U1", "part", "LQFP-48", name, IO6)), tag)

    def test_probe_and_real_mcu_coexist_no_multi(self):
        """探针座与真 MCU 同板：只能认一个主控，不报 MULTI。

        这是第 14 轮的原始故障现场 —— TC2050-STM32 与 STM32F103C8T6 同板，
        两条 SWD 网络被判成两个主控抢同一根线，报 2 条 MULTI、exit 2。
        """
        for tag, name in PROBES:
            with self.subTest(case=tag):
                comps = [
                    {"designator": "U1", "primitiveId": "a",
                     "componentType": "part", "name": "STM32F103C8T6",
                     "footprint": "Package_QFP:LQFP-48",
                     "pins": [{"number": str(i + 1), "name": n,
                               "net": {6: "SWDIO", 7: "SWCLK"}.get(i + 1)}
                              for i, n in enumerate(STM32_12)]},
                    {"designator": "U10", "primitiveId": "b",
                     "componentType": "part", "name": name, "footprint": "TC2050",
                     "pins": [{"number": str(i + 1), "name": str(i + 1),
                               "net": {3: "SWDIO", 4: "SWCLK"}.get(i + 1)}
                              for i in range(10)]},
                ]
                nets = [
                    {"net": "SWDIO", "pins": ["U1.6", "U10.3"], "degree": 2,
                     "isGlobal": False},
                    {"net": "SWCLK", "pins": ["U1.7", "U10.4"], "degree": 2,
                     "isGlobal": False},
                ]
                snap = parse_snapshot({"result": {
                    "netlistAvailable": True, "components": comps, "nets": nets}})
                con = build_contract(snap, RULES)
                self.assertEqual(
                    [c.designator for c in con.controllers], ["U1"], tag)
                self.assertFalse(
                    any(i.code == "MULTI_CONTROLLER_PIN_ON_NET" for i in con.issues),
                    tag)
    def test_debugger_and_real_mcu_coexist_no_multi(self):
        """调试器排针与真 MCU 同板：只能认一个主控，不报 MULTI。"""
        for tag, name in DEBUGGERS:
            with self.subTest(case=tag):
                u1_nets = {6: "SWDIO", 7: "SWCLK"}
                u9_nets = {3: "SWDIO", 4: "SWCLK"}
                comps = [
                    {"designator": "U1", "primitiveId": "a",
                     "componentType": "part", "name": "STM32F103C8T6",
                     "footprint": "Package_QFP:LQFP-48",
                     "pins": [{"number": str(i + 1), "name": n, "net": u1_nets.get(i + 1)}
                              for i, n in enumerate(STM32_12)]},
                    {"designator": "U9", "primitiveId": "b",
                     "componentType": "part", "name": name, "footprint": "XH",
                     "pins": [{"number": str(i + 1), "name": str(i + 1),
                               "net": u9_nets.get(i + 1)} for i in range(10)]},
                ]
                nets = [
                    {"net": "SWDIO", "pins": ["U1.6", "U9.3"], "degree": 2,
                     "isGlobal": False},
                    {"net": "SWCLK", "pins": ["U1.7", "U9.4"], "degree": 2,
                     "isGlobal": False},
                ]
                snap = parse_snapshot({"result": {
                    "netlistAvailable": True, "components": comps, "nets": nets}})
                con = build_contract(snap, RULES)
                self.assertEqual(
                    [c.designator for c in con.controllers], ["U1"], tag)
                self.assertFalse(
                    any(i.code == "MULTI_CONTROLLER_PIN_ON_NET" for i in con.issues),
                    tag)


class FixtureSnapshotControllerTest(unittest.TestCase):
    """夹具文件级集成：每个 case*.json 认出来的主控必须与预期一致。

    单元表管判定函数，这条管"真实夹具跑出来的结果"。两边一起过才算不退化。
    """

    EXPECTED = {
        "case1-esp32s3-clean.json": ["U1"],
        "case2-esp32s3-repin.json": ["U1"],
        "case3-multi-controller.json": ["U1", "U3"],
        "case4-pcb-drift.json": ["U1"],
        "case5-stm32f103.json": ["U1"],
        "case6-suffix-pins.json": ["U1"],
    }

    def test_fixture_controllers_match_expected(self):
        for fname, want in self.EXPECTED.items():
            with self.subTest(fixture=fname):
                doc = json.loads(
                    (ROOT / "fixtures" / fname).read_text(encoding="utf-8"))
                snap = parse_snapshot(doc)
                con = build_contract(snap, RULES)
                self.assertEqual([c.designator for c in con.controllers], want)


if __name__ == "__main__":
    unittest.main()