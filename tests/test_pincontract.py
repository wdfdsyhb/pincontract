"""pincontract 的可运行测试。只用标准库 unittest，不装任何依赖。

跑法（项目根下）：
    python -m unittest discover -s tests -v
或：
    python tests/test_pincontract.py

每个用例都对着 fixtures/ 下真实的快照 JSON 跑，不 mock 数据——
这些 JSON 就是 fixtures/build_fixtures.py 生成的、结构照抄 easyeda sch read 的返回。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.emit.c_header import (  # noqa: E402
    render_header,
    render_markdown,
    render_platformio,
)
from pincontract.ingest import IngestError, load_snapshot  # noqa: E402
from pincontract.lint import check, parse_firmware  # noqa: E402

FIXTURES = ROOT / "fixtures"
FIRMWARE = FIXTURES / "firmware"
RULES = RuleSet.load(FIXTURES / "pin-rules.json")


def contract_of(name: str):
    snap = load_snapshot(FIXTURES / name, project=name, page="1")
    return build_contract(snap, RULES)


def codes(conflicts) -> list[str]:
    return [c.code for c in conflicts]


class TestIngest(unittest.TestCase):
    """快照读入的守卫：不合法的输入要给出明确的错误码，不能静默降级。"""

    def test_reads_clean_case(self):
        snap = load_snapshot(FIXTURES / "case1-esp32s3-clean.json", project="case1", page="1")
        self.assertEqual(len(snap.components), 6)  # U1 R1 D1 SW1 R2 U2
        self.assertTrue(snap.netlist_available)
        self.assertGreater(len(snap.nets), 5)

    def test_resolves_pin_net(self):
        snap = load_snapshot(FIXTURES / "case1-esp32s3-clean.json", project="case1", page="1")
        self.assertEqual(snap.net_of("U1", "4"), "LED_CTRL")  # 焊盘 4 = IO4
        self.assertIsNone(snap.net_of("U1", "7"))  # 焊盘 7 = IO7，case1 里空着
        self.assertIsNone(snap.net_of("U1", "6"))

    def test_muted_netlist_is_an_error(self):
        """netlistAvailable=false 时不能当设计结论用，必须抛错。"""
        with self.assertRaises(IngestError) as cm:
            load_snapshot(FIXTURES / "case3-netlist-muted.json", project="muted", page="1")
        self.assertEqual(cm.exception.code, "NETLIST_MUTED")

    def test_missing_file(self):
        with self.assertRaises(IngestError) as cm:
            load_snapshot(FIXTURES / "nope.json", project="x", page="1")
        self.assertEqual(cm.exception.code, "SNAPSHOT_UNREADABLE")


class TestContract(unittest.TestCase):
    """正着生成：原理图 -> 契约。"""

    def setUp(self):
        self.c = contract_of("case1-esp32s3-clean.json")

    def test_single_controller(self):
        self.assertEqual(len(self.c.controllers), 1)
        self.assertEqual(self.c.controllers[0].designator, "U1")

    def test_assignable_pins(self):
        u1 = self.c.controllers[0]
        assignable = {p.number: p.net for p in u1.pins if p.assignable}
        self.assertEqual(assignable.get("4"), "LED_CTRL")
        self.assertEqual(assignable.get("5"), "BUTTON")
        self.assertEqual(assignable.get("8"), "I2C_SDA")
        self.assertEqual(assignable.get("9"), "I2C_SCL")

    def test_reserved_pins_are_locked(self):
        u1 = self.c.controllers[0]
        locked = {p.name for p in u1.pins if not p.assignable and not p.spare}
        # EN / USB / BOOT / UART 都是固定功能脚，不许固件随便改
        self.assertIn("EN", locked)
        self.assertIn("IO19", locked)
        self.assertIn("IO0", locked)

    def test_free_io_is_spare_not_locked(self):
        """没接网络的普通 IO 是 spare（可用），不能报成 locked。"""
        u1 = self.c.controllers[0]
        spare = [p for p in u1.pins if p.spare]
        self.assertGreaterEqual(len(spare), 10)
        self.assertTrue(all(p.name.startswith("IO") for p in spare))

    def test_no_errors_in_clean_case(self):
        errors = [i for i in self.c.issues if i.severity == "error"]
        self.assertEqual(errors, [], msg=codes(errors))

    def test_multi_controller_conflict_detected(self):
        """双主控抢同一网络：case3 必须报 MULTI_CONTROLLER_PIN_ON_NET。"""
        c = contract_of("case3-multi-controller.json")
        self.assertEqual(len(c.controllers), 2)
        found = [i for i in c.issues if i.code == "MULTI_CONTROLLER_PIN_ON_NET"]
        self.assertGreaterEqual(len(found), 6)
        subjects = {i.subject for i in found}
        self.assertIn("LED_CTRL", subjects)
        self.assertIn("I2C_SDA", subjects)


class TestEmit(unittest.TestCase):
    """输出物：C 头文件、PlatformIO 片段、Markdown 表。"""

    def setUp(self):
        self.c = contract_of("case1-esp32s3-clean.json")
        self.h = render_header(self.c, rules_sha="dead" * 16, filename="board_pins.h")

    def test_header_has_guard_and_defines(self):
        self.assertIn("#ifndef", self.h)
        self.assertIn("#define", self.h)
        self.assertIn("BOARD_U1_LED_CTRL", self.h)
        self.assertIn("BOARD_U1_BUTTON", self.h)
        self.assertIn("BOARD_U1_I2C_SDA", self.h)

    def test_plain_number_is_bare(self):
        """ESP32 的 IO 号在固件里就是裸数字，别包成字符串。"""
        line = next(l for l in self.h.splitlines() if "BOARD_U1_LED_CTRL " in l or "BOARD_U1_LED_CTRL\t" in l)
        self.assertRegex(line.strip(), r"^#define BOARD_U1_LED_CTRL +4$")

    def test_provenance_banner(self):
        """每个头文件都要能追到是哪份快照、哪份规则生成的。"""
        self.assertIn("pincontract", self.h)
        self.assertIn("deaddeaddeaddead", self.h)  # rules sha 前 16 位
        self.assertIn("board_pins.h", self.h)

    def test_spare_and_locked_sections(self):
        self.assertIn("SPARE_IO6", self.h)
        self.assertIn("LOCKED", self.h)

    def test_platformio_fragment(self):
        pio = render_platformio(self.c, board="esp32-s3-devkitc-1", env="board")
        self.assertIn("[env:board]", pio)
        self.assertIn("board = esp32-s3-devkitc-1", pio)

    def test_markdown_table(self):
        md = render_markdown(self.c)
        self.assertIn("LED_CTRL", md)
        self.assertIn("|", md)


class TestLint(unittest.TestCase):
    """反着校验：固件头文件 -> 与原理图比对。"""

    def _run(self, case: str, fw: str):
        c = contract_of(case)
        pins = parse_firmware([FIRMWARE / fw])
        return check(c, pins)

    def test_good_firmware_no_conflict(self):
        """正常固件（含 (gpio_num_t) / GPIO_NUM_ 别名）不能误报。"""
        got = self._run("case1-esp32s3-clean.json", "esp32s3-good")
        self.assertEqual(got, [], msg=codes(got))

    def test_drift_detected_after_revision(self):
        """硬件把 LED 从 IO4 挪到 IO7，固件还写 4 —— 必须报且给出正确编号。"""
        got = self._run("case2-esp32s3-repin.json", "esp32s3-drift")
        mismatch = [c for c in got if c.code == "PIN_NUMBER_MISMATCH"]
        self.assertEqual(len(mismatch), 1, msg=codes(got))
        self.assertEqual(mismatch[0].macro, "BOARD_U1_LED_CTRL")
        self.assertEqual(mismatch[0].firmware_pin, "4")
        self.assertIn("7", mismatch[0].schematic_pin)
        self.assertIn("7", mismatch[0].fix)

    def test_drift_invisible_before_revision(self):
        """同一份固件对旧原理图是对的——证明报错真来自设计变更，不是噪声。"""
        got = self._run("case1-esp32s3-clean.json", "esp32s3-drift")
        self.assertEqual([c for c in got if c.code == "PIN_NUMBER_MISMATCH"], [])

    def test_net_name_typo(self):
        got = self._run("case1-esp32s3-clean.json", "esp32s3-badnet")
        bad = [c for c in got if c.code == "NET_NOT_IN_SCHEMATIC"]
        self.assertEqual(len(bad), 2, msg=codes(got))
        self.assertEqual({c.net for c in bad}, {"LED_CONTROL", "TEMP_SENSE"})

    def test_multi_controller_shared_net(self):
        got = self._run("case3-multi-controller.json", "mcu-b")
        shared = [c for c in got if c.code == "NET_SHARED_BY_CONTROLLERS"]
        self.assertGreaterEqual(len(shared), 2)
        self.assertTrue(any("U1" in (c.schematic_pin or "") and "U3" in (c.schematic_pin or "") for c in shared))

    def test_reserved_pin_use_warns(self):
        got = self._run("case3-multi-controller.json", "mcu-b")
        reserved = [c for c in got if c.code == "FIRMWARE_PIN_ON_RESERVED"]
        self.assertGreaterEqual(len(reserved), 2)

    def test_severity_and_exit_mapping(self):
        from pincontract.cli import exit_code_for
        got = self._run("case1-esp32s3-clean.json", "esp32s3-badnet")
        self.assertEqual(exit_code_for(got), 2)
        self.assertEqual(exit_code_for([]), 0)


class TestRuleSet(unittest.TestCase):
    """规则表是唯一允许写"猜"的地方，猜不出必须留空。"""

    def test_esp32_io_mapping(self):
        self.assertEqual(RULES.firmware_pin("IO4", "ESP32-S3-WROOM-1-N8R8"), ("4", "espressif-io"))
        self.assertEqual(RULES.firmware_pin("IO45", "ESP32-S3-WROOM-1-N8R8"), ("45", "espressif-io"))

    def test_stm32_port_mapping(self):
        self.assertEqual(RULES.firmware_pin("PA5", "STM32F103C8T6")[0], "PA5")
        self.assertEqual(RULES.firmware_pin("PC13", "STM32F103C8T6")[0], "PC13")

    def test_unknown_pin_has_no_guess(self):
        """推不出编号就返回 None，绝不填默认值。"""
        self.assertIsNone(RULES.firmware_pin("EP", "ESP32-S3-WROOM-1-N8R8")[0])
        self.assertIsNone(RULES.firmware_pin("3V3", "SHT40")[0])

    def test_suffix_pin_names_resolve(self):
        """真实器件库把备选功能写进脚名：PA5_SPI1_SCK、PB0/ADC12_IN8、IO4/U1TXD。

        严格锚定的规则对这些脚一条也匹配不上，整个工具会退化成「全未解析」。
        归一化只影响查找——返回的仍是裸端口名，报告里继续用原始脚名。
        """
        self.assertEqual(RULES.firmware_pin("PA5_SPI1_SCK", "STM32F103C8T6"), ("PA5", "stm32-pa-pk"))
        self.assertEqual(RULES.firmware_pin("PB0/ADC12_IN8", "STM32F103C8T6"), ("PB0", "stm32-pa-pk"))
        self.assertEqual(RULES.firmware_pin("PA14/JTCK-SWCLK", "STM32F103C8T6"), ("PA14", "stm32-pa-pk"))
        self.assertEqual(RULES.firmware_pin("IO4/U1TXD", "ESP32-S3-WROOM-1-N8R8"), ("4", "espressif-io"))
        # 归一化不制造幻觉：没有真端口名的脚照样 None
        self.assertIsNone(RULES.firmware_pin("SPI1_SCK", "STM32F103C8T6")[0])
        self.assertIsNone(RULES.firmware_pin("VDD_SPI", "STM32F103C8T6")[0])


class TestPinnames(unittest.TestCase):
    """脚名归一化是纯函数，单独锁住边界。"""

    def test_variants_keep_original_first(self):
        from pincontract.pinnames import variants

        self.assertEqual(variants("PA5_SPI1_SCK"), ["PA5_SPI1_SCK", "PA5", "SPI1", "SCK"])
        self.assertEqual(variants("IO4"), ["IO4"])
        self.assertEqual(variants(""), [])
        self.assertEqual(variants("  PA6/ADC12_IN6  "), ["PA6/ADC12_IN6", "PA6", "ADC12", "IN6"])

    def test_dot_is_not_a_separator(self):
        """NRF 的 P1.02 里那个点是端口号的一部分，切了就把 P1 和 02 拆散。"""
        from pincontract.pinnames import stem, variants

        self.assertEqual(variants("P1.02"), ["P1.02"])
        self.assertEqual(stem("P1.02"), "P1.02")


class TestSuffixPinSnapshot(unittest.TestCase):
    """整条链路：带后缀脚名的快照要能出完整契约，而不是一堆 UNRESOLVED。"""

    def test_all_signals_resolve(self):
        contract = contract_of("case6-suffix-pins.json")
        doc = contract.to_dict()
        self.assertEqual(doc["summary"]["unresolved"], 0)
        self.assertEqual(doc["summary"]["controllers"], 1)

    def test_firmware_pin_is_bare_port(self):
        contract = contract_of("case6-suffix-pins.json")
        ctrl = contract.to_dict()["controllers"][0]
        by_name = {p["name"]: p for p in ctrl["pins"]}
        self.assertEqual(by_name["PA5_SPI1_SCK"]["firmwarePin"], "PA5")
        self.assertEqual(by_name["PB0/ADC12_IN8"]["firmwarePin"], "PB0")
        # 报告里保留原始脚名，不能被归一化改写
        self.assertIn("PB0/ADC12_IN8", by_name)

    def test_suffix_swd_pin_still_reserved(self):
        """PA13_SWDIO 带后缀，保留脚判定不能漏——漏了固件就敢往 SWD 脚上推挽输出。"""
        contract = contract_of("case6-suffix-pins.json")
        ctrl = contract.to_dict()["controllers"][0]
        pin = next(p for p in ctrl["pins"] if p["name"] == "PA13_SWDIO")
        self.assertFalse(pin["assignable"])
        self.assertIn("SWD", pin["reservedReason"] or "")


class TestListControllers(unittest.TestCase):
    """--list-controllers 是错误提示里指名的开关，必须真的存在且能跑。"""

    def test_lists_mcu(self):
        from pincontract.cli import main

        import contextlib
        import io

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["gen", str(FIXTURES / "case1-esp32s3-clean.json"), "--list-controllers"])
        self.assertEqual(code, 0)
        out = buf.getvalue()
        self.assertIn("U1", out)
        self.assertIn("ESP32-S3-WROOM-1-N8R8", out)
        # 从属器件不能被当成主控列出来
        self.assertNotIn("SHT40", out)

    def test_no_mcu_returns_3(self):
        from pincontract.cli import main

        import contextlib
        import io

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = main(["gen", str(FIXTURES / "case3-netlist-muted.json"), "--list-controllers"])
        self.assertIn(code, (1, 3))


class TestRealEdaSnapshot(unittest.TestCase):
    """真实工程快照：demo/snapshot.json 是 capture.py 从嘉立创EDA 抓下来的原样输出，
    不是构造的 fixtures。这一组用例证明"接真的工程数据也能跑"。

    demo/ 不在时整组跳过（仓库里只放抓取结果，别人 clone 下来照样能跑）。
    """

    LIVE = ROOT / "demo" / "snapshot.json"

    def setUp(self):
        if not self.LIVE.exists():
            self.skipTest("demo/snapshot.json 不存在，跑 capture.py 抓一次再测试")

    def test_project_name_from_context(self):
        """工程名不该靠"文件名"猜，也不该出现 'unnamed'。"""
        snap = load_snapshot(self.LIVE)
        self.assertEqual(snap.project, "pincontract-demo")
        self.assertNotEqual(snap.page, "all")

    def test_netlist_is_authoritative(self):
        """每只脚的网络必须来自官方网表，不是几何推断。"""
        snap = load_snapshot(self.LIVE)
        self.assertTrue(snap.netlist_available)
        self.assertEqual(snap.net_of("U1", "4"), "LED_GPIO")
        self.assertEqual(snap.net_of("U1", "27"), "BOOT")
        self.assertEqual(snap.net_of("U1", "36"), "U0RXD")
        self.assertIsNone(snap.net_of("U1", "5"))  # 打了 NC 的脚不该有线

    def test_gnd_reaches_every_ground_pin(self):
        snap = load_snapshot(self.LIVE)
        gnd = next(n for n in snap.nets if "U1.1" in n.pins)
        self.assertIn("U1.40", gnd.pins)
        self.assertIn("U1.41", gnd.pins)  # EPAD 也是地
        self.assertIn("C1.2", gnd.pins)
        self.assertGreaterEqual(gnd.degree, 6)

    def test_generates_header_without_guessing(self):
        """真实快照上：1 个可分配脚、27 个空脚，且不凭空造编号。

        27 不是随手写的：这块板子 41 个脚里，GND/3V3/EN/RXD0/TXD0/EPAD 是固定功能，
        IO0/IO3/IO45/IO46 是 ESP32-S3 的 strap 脚，IO19/IO20 是默认 USB，
        都算 locked；剩下 27 个才是真能交给固件用的。
        """
        snap = load_snapshot(self.LIVE)
        c = build_contract(snap, RULES)
        self.assertEqual(len(c.controllers), 1)
        assignable = [p for p in c.controllers[0].pins if p.assignable]
        self.assertEqual([p.net for p in assignable], ["LED_GPIO"])
        self.assertEqual(assignable[0].firmware_pin, "4")
        spare = [p for p in c.controllers[0].pins if p.spare]
        self.assertEqual(len(spare), 27)
        spare_names = {p.name for p in spare}
        # S3 的 strap 脚与 USB 脚是 locked
        self.assertNotIn("IO3", spare_names)
        self.assertNotIn("IO45", spare_names)
        self.assertNotIn("IO19", spare_names)
        self.assertNotIn("IO20", spare_names)
        # 初代 ESP32 的 strap 脚（IO2/IO12/IO15）在 S3 上可以用，不该被误锁
        self.assertIn("IO2", spare_names)
        self.assertIn("IO12", spare_names)
        header = render_header(c)
        self.assertIn("#define BOARD_U1_LED_GPIO 4", header)
        self.assertIn("ESP32-S3-WROOM-1", header)  # 器件名已回填，不是 ={Manufacturer Part}

    def test_real_board_catches_drift(self):
        """真实板子上：固件写 LED_CTRL 而图上是 LED_GPIO —— 必须报错。"""
        snap = load_snapshot(self.LIVE)
        c = build_contract(snap, RULES)
        fw = parse_firmware([FIRMWARE / "esp32s3-drift"])
        got = check(c, fw)
        found = codes(got)
        self.assertIn("NET_NOT_IN_SCHEMATIC", found)
        self.assertIn("SIGNAL_MISSING_IN_FIRMWARE", found)


if __name__ == "__main__":
    unittest.main(verbosity=2)
