"""第二十六轮：排针侧契约（载板/扩展板没有主控时的交付物）。

用真实三页扩展板快照 demo/snapshot-3page-pcb.json 做断言——那份快照是
esp32s3-ai-module-board 的真机 sch read 结果，46 器件 32 网络，板上没有 MCU，
只有两排 2x22 排针加一堆板载外设。
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from pincontract.contract import RuleSet
from pincontract.emit.header_c import render_header_c, render_header_markdown
from pincontract.header import build_header_contract, is_header_port
from pincontract.ingest import load_snapshot

ROOT = Path(__file__).resolve().parent.parent
RULES = RuleSet.load(ROOT / "fixtures" / "pin-rules.json")
SNAP = ROOT / "demo" / "snapshot-3page-pcb.json"


class HeaderPortDetection(unittest.TestCase):
    """谁算排针。真机上 U1/U2 是排针，J 前缀也可能是继电器，所以判定不能只看前缀。"""

    @classmethod
    def setUpClass(cls):
        cls.snap = load_snapshot(SNAP)

    def test_u1_u2_detected_as_headers(self):
        # 位号是 U 但封装是 HDR-TH_22P，靠前缀判会整块漏掉——这正是要防的。
        for desig in ("U1", "U2"):
            comp = self.snap.component(desig)
            self.assertIsNotNone(comp, desig)
            self.assertTrue(is_header_port(comp), f"{desig} 应识别为排针")

    def test_j_headers_detected(self):
        for desig in ("J2", "J3", "J4", "J6", "J7", "J12", "J13"):
            comp = self.snap.component(desig)
            self.assertIsNotNone(comp, desig)
            self.assertTrue(is_header_port(comp), f"{desig} 应识别为排针")

    def test_microsd_socket_excluded(self):
        # J9 是 TF-SMD MicroSD 卡座：也"对外"，但语义是插卡，混进脚位表会误导接线。
        comp = self.snap.component("J9")
        self.assertIsNotNone(comp)
        self.assertFalse(is_header_port(comp), "MicroSD 卡座不该算排针")

    def test_chips_not_mistaken_for_headers(self):
        # 板载外围芯片脚名带语义（VDD/SDA/IO），不能被当排针。
        for desig in ("U3", "U8", "U9", "U10", "U11", "D1", "J5"):
            comp = self.snap.component(desig)
            if comp is None:
                continue
            self.assertFalse(is_header_port(comp), f"{desig} 不该被当排针")


class HeaderContractBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = load_snapshot(SNAP)
        cls.c = build_header_contract(cls.snap, RULES)
        cls.d = cls.c.to_dict()

    def test_no_errors(self):
        codes = [i.code for i in self.c.issues if i.severity == "error"]
        self.assertEqual([], codes)

    def test_port_counts(self):
        # 三页板实测：10 个排针、80 个脚位。
        self.assertEqual(10, self.d["summary"]["ports"])
        self.assertEqual(80, self.d["summary"]["portPins"])

    def test_u1_pin_map_matches_real_board(self):
        # U1 逐脚网络来自真机网表，不是猜的：4=LIGHT_AO、5=I2S_BCLK…21=5V、22=GND。
        u1 = next(p for p in self.d["ports"] if p["designator"] == "U1")
        by_num = {p["number"]: p["net"] for p in u1["pins"]}
        self.assertEqual("LIGHT_AO", by_num["4"])
        self.assertEqual("I2S_BCLK", by_num["5"])
        self.assertEqual("LED_DIN", by_num["11"])
        self.assertEqual("LCD_RST", by_num["20"])
        self.assertEqual("5V", by_num["21"])
        self.assertEqual("GND", by_num["22"])
        self.assertIsNone(by_num["3"])
        self.assertEqual("nc", next(p["role"] for p in u1["pins"] if p["number"] == "3"))

    def test_power_and_ground_roles(self):
        u1 = next(p for p in self.d["ports"] if p["designator"] == "U1")
        roles = {p["number"]: p["role"] for p in u1["pins"]}
        self.assertEqual("power", roles["1"])   # 3V3
        self.assertEqual("power", roles["21"])  # 5V
        self.assertEqual("ground", roles["22"])  # GND

    def test_net_direction_from_rules(self):
        nets = {n["net"]: n for n in self.d["nets"]}
        self.assertEqual("output", nets["LCD_BL"]["direction"])
        self.assertEqual("bidir", nets["I2C_SCL"]["direction"])
        self.assertEqual("input", nets["STOP_KEY"]["direction"])

    def test_landing_lists_all_ports(self):
        # I2C_SCL 在 J13.4 与 U2.5 两处都有——同一根网络能引到多个排针。
        nets = {n["net"]: n for n in self.d["nets"]}
        landings = {(h["designator"], h["pin"]) for h in nets["I2C_SCL"]["headerPins"]}
        self.assertEqual({("J13", "4"), ("U2", "5")}, landings)

    def test_loads_recorded(self):
        nets = {n["net"]: n for n in self.d["nets"]}
        # I2C 挂四个板载从设备；这些是"外部主控要驱动的负载"，必须出现在契约里。
        load_desigs = {l["designator"] for l in nets["I2C_SDA"]["loads"]}
        self.assertEqual({"U8", "U9", "U10", "U11"}, load_desigs)

    def test_internal_nets_not_on_headers(self):
        # KEY / SW_NODE 只在板内走，排针摸不到。
        # 5V_USB 曾经也在这里，直到 _RAIL_RE 认下 "5V_IN" 这类带下划线的轨名——
        # 电源网络本来就不该出现在"板内自足信号"清单里，出去才是对的。
        names = {n["net"] for n in self.d["internal"]}
        self.assertEqual({"KEY", "SW_NODE"}, names)
        self.assertNotIn("5V_USB", names)

    def test_all_signal_nets_reachable(self):
        # 这个模块的每条对外信号都能在排针上摸到（否则"对外"就无从谈起）。
        self.assertEqual(
            self.d["summary"]["signalNets"], self.d["summary"]["reachableNets"]
        )


class HeaderPortFilter(unittest.TestCase):
    def test_explicit_port_list(self):
        snap = load_snapshot(SNAP)
        c = build_header_contract(snap, RULES, ports=["U1"])
        self.assertEqual(["U1"], [p.designator for p in c.ports])
        # 只给 U1 时，J2/J3 等排针上的落点不该出现。
        nets = {n.net: n for n in c.nets}
        landings = {(d, p) for d, p in nets["I2S_BCLK"].header_pins}
        self.assertEqual({("U1", "5")}, landings)

    def test_other_headers_are_not_loads(self):
        # 只选 U1 时，J2/J3/J4 这些没被选中的排针仍然是排针，
        # 不能掉进"板内负载"那一列——否则接线表会凭空多出一批负载，
        # 而它们其实只是同一根线在另一排上的出口。
        snap = load_snapshot(SNAP)
        c = build_header_contract(snap, RULES, ports=["U1"])
        nets = {n.net: n for n in c.nets}
        self.assertEqual([], nets["I2S_BCLK"].loads)
        # 真负载（MicroSD 卡座）照样要记。
        self.assertEqual(
            {"J9"}, {l.designator for l in nets["LCD_MOSI"].loads}
        )

    def test_internal_is_board_wide_not_selection_wide(self):
        # 板内自足的判据是"任何一排排针上都摸不到"，不是"这次选的排针上摸不到"。
        # DS_DQ 挂在 U1.8 与 J6.3 上：只选 U1 时它仍是可达的（经 J6 出去），
        # 不能因为 U1 之外还有落点就把它降级成板内自足；
        # KEY / SW_NODE 任何一排都摸不到，选谁都是板内自足。
        snap = load_snapshot(SNAP)
        c = build_header_contract(snap, RULES, ports=["U1"])
        names = {n.net for n in c.internal}
        self.assertEqual({"KEY", "SW_NODE"}, names)
        self.assertIn("DS_DQ", {n.net for n in c.nets})

    def test_unknown_port_reports_not_found(self):
        snap = load_snapshot(SNAP)
        c = build_header_contract(snap, RULES, ports=["ZZ9"])
        codes = [i.code for i in c.issues]
        self.assertIn("HEADER_NOT_FOUND", codes)
        self.assertEqual([], c.ports)


class HeaderRendering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = load_snapshot(SNAP)
        cls.c = build_header_contract(cls.snap, RULES)

    def test_header_c_has_macros(self):
        h = render_header_c(self.c)
        self.assertIn('#define BOARD_U1_PIN04  "LIGHT_AO"', h)
        self.assertIn('#define BOARD_U1_PIN22  "GND"', h)
        self.assertIn('#define BOARD_U1_PIN03  "NC"', h)
        self.assertIn('#define BOARD_NET_I2C_SCL  "I2C_SCL"', h)
        self.assertIn("#define BOARD_NET_I2C_SCL_DIR  BIDIR", h)
        self.assertIn('#define BOARD_NET_I2C_SCL_ON  "J13.4,U2.5"', h)
        self.assertIn("#ifndef BOARD_HEADER_H", h)

    def test_header_c_no_firmware_pin_invented(self):
        """排针侧不能编造固件引脚号——那是 MCU 侧契约的事。

        这条是防回归：把 header 并回 gen、或者给排针脚硬塞一个"引脚号"，
        生成的头文件里就会出现 BOARD_U1_PIN04 之外还带数字的东西。
        """
        h = render_header_c(self.c)
        for line in h.splitlines():
            if line.startswith("#define BOARD_U1_PIN"):
                # 值必须是带引号的网络名或 "NC"，不是裸数字。
                value = line.split("  ", 1)[1].strip()
                self.assertTrue(value.startswith('"'), line)

    def test_markdown_has_tables(self):
        md = render_header_markdown(self.c)
        self.assertIn("# 排针接线契约", md)
        self.assertIn("| 网络 | 方向 | 排针落点 | 板内负载 |", md)
        self.assertIn("| 4 | LIGHT_AO | signal |", md)

    def test_json_roundtrip(self):
        d = json.loads(json.dumps(self.c.to_dict(), ensure_ascii=False))
        self.assertEqual("header", d["kind"])
        self.assertEqual(1, d["schemaVersion"])


if __name__ == "__main__":
    unittest.main()
