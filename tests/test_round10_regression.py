"""第十轮收口：把第六到十轮所有主控判定场景固化成一张全量回归表。

背景：is_mcu 从「脚数阈值→堆关键词→反向排除→分级判据」改了五轮，
每加一个词就误伤一批连接器，每收紧一次又误杀一批真 MCU。
这张表把两边都钉死，以后动判据代码先跑这里。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "fixtures"))

from pincontract.contract import RuleSet, build_contract  # noqa: E402
from pincontract.ingest import parse_snapshot  # noqa: E402
from pincontract.roles import is_mcu  # noqa: E402

RULES = RuleSet.load(ROOT / "fixtures" / "pin-rules.json")


class ControllerRoleFullRegressionTest(unittest.TestCase):
    def _mk(self, desig='U1', ctype='IC', fp='', name='', pin_names=None):
        names = pin_names or ['1', '2', '3', '4', '5', '6']
        pins = [{'number': str(i + 1), 'name': n, 'net': None} for i, n in enumerate(names)]
        doc = {'result': {
            'netlistAvailable': True,
            'components': [{'designator': desig, 'primitiveId': 'fr', 'componentType': ctype,
                            'name': name, 'footprint': fp, 'pins': pins}],
            'nets': [],
        }}
        return parse_snapshot(doc)

    def test_round6_small_pin_mcus_recognized(self):
        cases = [
            ('ATtiny85', 'U1', 'IC', 'SOP-8', 'ATtiny85',
             ['PB0', 'PB1', 'PB2', 'PB3', 'PB4', 'PB5', 'VCC', 'GND']),
            ('PIC10F200', 'P1', 'IC', 'SOT-23-6', 'PIC10F200',
             ['GP0', 'GP1', 'GP2', 'GP3', 'VDD', 'GND']),
            ('MSP430G2231', 'U1', 'IC', 'DIP-14', 'MSP430G2231',
             ['P1.0', 'P1.1', 'P1.2', 'P1.3', 'P1.4', 'P1.5', 'VCC', 'GND', 'RST']),
        ]
        for tag, desig, ctype, fp, name, pins in cases:
            with self.subTest(case=tag):
                snap = self._mk(desig, ctype, fp, name, pins)
                self.assertTrue(is_mcu(snap.component(desig)), tag)

    def test_round7_avr_family_not_generic_word(self):
        self.assertFalse(is_mcu(self._mk('J3', 'Connector', 'PinHeader_2x06',
                                         'AVR-ISP-6', ['MOSI', 'MISO', 'SCK', 'RESET', 'VCC', 'GND']).component('J3')))
        self.assertTrue(is_mcu(self._mk('U1', 'IC', 'DIP-28_Socket', 'ATmega328P',
                                        ['PD0', 'PD1', 'PD2', 'PD3', 'PD4', 'PD5', 'VCC', 'GND']).component('U1')))

    def test_round8_connectors_excluded_by_hard_evidence(self):
        cases = [
            ('J8 type+name', 'J8', 'Connector', 'DIP-14', 'MSP430-JTAG-14'),
            ('J6 footprint', 'J6', 'IC', 'PinHeader_1x06', 'ESP32-Debug'),
            ('TP1 prefix', 'TP1', 'IC', 'DIP-6', 'ESP32-Debug'),
            ('JST footprint', 'X2', '', 'JST-XH-6', 'XH-6'),
        ]
        for tag, desig, ctype, fp, name in cases:
            with self.subTest(case=tag):
                snap = self._mk(desig, ctype, fp, name)
                self.assertFalse(is_mcu(snap.component(desig)), tag)

    def test_round9_auxiliary_words_not_kill_real_mcu(self):
        self.assertTrue(is_mcu(self._mk('U1', 'IC', 'QFN-48', 'ESP32-JTAG-Debug',
                                        ['IO0', 'IO1', 'IO2', 'IO4', 'IO5', 'EN', 'GND']).component('U1')))
        self.assertFalse(is_mcu(self._mk('X1', '', '', 'part',
                                         ['GP0', 'GP1', 'GP2', 'GP3', 'GP4', 'GND']).component('X1')))
        self.assertFalse(is_mcu(self._mk('U2', 'IC', '', 'GPIO-6',
                                         ['IO0', 'IO1', 'IO2', 'IO3', 'IO4', 'GND']).component('U2')))

    def test_round10_family_word_not_resurrect_jtag_header(self):
        cases = [
            ('U8/IC/no-fp', 'U8', 'IC', '', 'MSP430-JTAG-14'),
            ('U8/no-type-no-fp', 'U8', '', '', 'MSP430-JTAG-14'),
            ('P8/IC/DIP-14', 'P8', 'IC', 'DIP-14', 'MSP430-JTAG-14'),
        ]
        jtag_pins = ['TCK', 'TMS', 'TDI', 'TDO', 'RST', 'VCC', 'GND', 'NC']
        for tag, desig, ctype, fp, name in cases:
            with self.subTest(case=tag):
                snap = self._mk(desig, ctype, fp, name, jtag_pins)
                self.assertFalse(is_mcu(snap.component(desig)), tag)
        self.assertTrue(is_mcu(self._mk('U1', 'IC', 'DIP-14', 'MSP430F5529',
                                        ['P1.0', 'P1.1', 'P1.2', 'P1.3', 'P2.0', 'P2.1', 'VCC', 'GND']).component('U1')))

    def test_round10_placeholder_with_real_footprint_recognized(self):
        pins = ['PA0', 'PA1', 'PA2', 'PA3', 'PA4', 'PA5', 'PA6', 'PA7',
                'PB0', 'PB1', 'PB2', 'PB3', 'PB4', 'PB5', 'PB6', 'PB7',
                'VDD', 'VSS', 'NRST', 'BOOT0', 'PC0', 'PC1', 'PC2', 'PC3',
                'PC4', 'PC5', 'PC6', 'PC7']
        snap = self._mk('U1', 'IC', 'LQFP-48', '={Manufacturer Part}', pins)
        self.assertTrue(is_mcu(snap.component('U1')))
        con = build_contract(snap, RULES)
        self.assertFalse(any(i.code == 'NO_CONTROLLER' for i in con.issues))
        bare = self._mk('U1', '', '', '={Manufacturer Part}', ['1', '2', '3', '4', '5', '6'])
        self.assertFalse(is_mcu(bare.component('U1')))

    def test_round11_strong_word_in_header_name(self):
        # 名字里的强词（STM32）压不过「纯数字脚名 + 调试词」这条排针特征。
        cases = [
            ('STM32-JTAG-14 无封装', 'U8', 'IC', '', 'STM32-JTAG-14'),
            ('STM32-JTAG-14 DIP-14', 'U8', 'IC', 'DIP-14', 'STM32-JTAG-14'),
            ('STM32-SWD-20 无封装', 'U8', 'IC', '', 'STM32-SWD-20'),
        ]
        numeric_pins = [str(i) for i in range(1, 15)]
        for tag, desig, ctype, fp, name in cases:
            with self.subTest(case=tag):
                snap = self._mk(desig, ctype, fp, name, numeric_pins)
                self.assertFalse(is_mcu(snap.component(desig)), tag)
        # 名字带强词 + 真 IO 脚名，仍是主控（硬证据赢）
        self.assertTrue(is_mcu(self._mk('U1', 'IC', 'LQFP-48', 'STM32-JTAG-Debug',
                                        ['PA0', 'PA1', 'PA2', 'PA3', 'PB0', 'PB1',
                                         'VCC', 'GND']).component('U1')))

    def test_round11_placeholder_needs_no_pin_threshold(self):
        # 占位符不再靠「脚数 ≥ 20」：IO 命名脚占多数就认，小脚数也认。
        cases = [
            ('12 脚 LQFP-48 STM32 占位符', 'LQFP-48',
             ['PA5', 'PB0', 'PB6', 'PB7', 'PA9', 'PA10',
              'PA13', 'PA14', 'PC13', 'PC14', 'PC15', 'PD0']),
            ('8 脚 SOP-8 ATtiny 占位符', 'SOP-8',
             ['PB0', 'PB1', 'PB2', 'PB3', 'PB4', 'PB5', 'GND', 'VCC']),
        ]
        for tag, fp, pins in cases:
            with self.subTest(case=tag):
                snap = self._mk('U1', 'IC', fp, '={Manufacturer Part}', pins)
                self.assertTrue(is_mcu(snap.component('U1')), tag)
        # 纯数字脚名的占位符仍不认（没有 IO 特征，不能靠猜）
        bare = self._mk('U1', 'IC', 'LQFP-48', '={Manufacturer Part}',
                        [str(i) for i in range(1, 13)])
        self.assertFalse(is_mcu(bare.component('U1')))

    def test_round11_real_mcu_with_jtag_in_name(self):
        # 名字里有 jtag 但脚名是端口/IO 命名 → 真 MCU，靠硬证据认。
        cases = [
            ('MSP430-JTAG-MCU', 'U1', 'IC', 'LQFP-64', 'MSP430-JTAG-MCU',
             ['P1.0', 'P1.1', 'P1.2', 'P1.3', 'P2.0', 'P2.1', 'P2.2', 'P2.3']),
            ('ESP32-JTAG-Debug', 'U1', 'IC', 'QFN-48', 'ESP32-JTAG-Debug',
             ['IO0', 'IO1', 'IO2', 'IO3', 'IO4', 'IO5', 'IO6', 'IO7']),
            ('ATmega-JTAG-MCU', 'U1', 'IC', 'TQFP-32', 'ATmega-JTAG-MCU',
             ['PD0', 'PD1', 'PD2', 'PD3', 'PB0', 'PB1', 'VCC', 'GND']),
        ]
        for tag, desig, ctype, fp, name, pins in cases:
            with self.subTest(case=tag):
                snap = self._mk(desig, ctype, fp, name, pins)
                self.assertTrue(is_mcu(snap.component(desig)), tag)

    def test_round11_placeholder_and_header_names_rejected(self):
        # 名字本身就是排针/占位符描述 → 硬否，脚名再像 IO 也不算主控。
        cases = [
            ('part', 'X1', 'part'),
            ('part-2', 'X1', 'part-2'),
            ('GPIO-6', 'U2', 'GPIO-6'),
            ('JST-Header', 'U2', 'JST-Header'),
            ('Connector-Breakout', 'U2', 'Connector-Breakout'),
        ]
        io_pins = ['IO0', 'IO1', 'IO2', 'IO3', 'IO4', 'GND']
        for tag, desig, name in cases:
            with self.subTest(case=tag):
                snap = self._mk(desig, 'IC', 'LQFP-48', name, io_pins)
                self.assertFalse(is_mcu(snap.component(desig)), tag)

    def test_controller_override_unconditional(self):
        snap = self._mk('U1', '', '', '', ['1', '2', '3', '4', '5', '6'])
        self.assertFalse(is_mcu(snap.component('U1')))
        forced = build_contract(snap, RULES, controller_designators={'U1'})
        self.assertEqual([c.designator for c in forced.controllers], ['U1'])
        self.assertFalse(any(i.code == 'NO_CONTROLLER' for i in forced.issues))
        self.assertTrue(any(i.code == 'CONTROLLER_FORCED' for i in forced.issues))


if __name__ == '__main__':
    unittest.main()
