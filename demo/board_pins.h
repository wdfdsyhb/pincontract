/*
 * board_pins.h
 * 由 pincontract 从嘉立创EDA原理图网表生成 —— 请勿手改。
 *
 * 工程: pincontract-demo    图页: aa947935cee9d394
 * 快照: 53c2ae922616e1be  生成于 2026-12-15T04:33:37+00:00
 * 规则: fixtures/pin-rules.json (226428bcbb897f84)
 *
 * 重新生成:
 *   python -m pincontract capture --project pincontract-demo --out snapshot.json --header board_pins.h
 *   （capture 内部即 easyeda sch read + sch list，不要手写 --page）
 */

#ifndef BOARD_BOARD_PINS_H_
#define BOARD_BOARD_PINS_H_

#include <stdint.h>

/* ---- 主控 U1  ESP32-S3-WROOM-1  ---- */
#define BOARD_U1_PART "ESP32-S3-WROOM-1"
#define BOARD_U1_PIN_COUNT 41u

/* U1.4 (IO4) -> LED_GPIO  [规则 espressif-io] */
#define BOARD_U1_LED_GPIO 4
#define BOARD_U1_LED_GPIO_NET "LED_GPIO"

/* ---- 空脚：可用但本版未接东西（改板时优先派活给这些脚）---- */
/* U1.5 (IO5) 空闲 */
#define BOARD_U1_SPARE_IO5 5
/* U1.6 (IO6) 空闲 */
#define BOARD_U1_SPARE_IO6 6
/* U1.7 (IO7) 空闲 */
#define BOARD_U1_SPARE_IO7 7
/* U1.8 (IO15) 空闲 */
#define BOARD_U1_SPARE_IO15 15
/* U1.9 (IO16) 空闲 */
#define BOARD_U1_SPARE_IO16 16
/* U1.10 (IO17) 空闲 */
#define BOARD_U1_SPARE_IO17 17
/* U1.11 (IO18) 空闲 */
#define BOARD_U1_SPARE_IO18 18
/* U1.12 (IO8) 空闲 */
#define BOARD_U1_SPARE_IO8 8
/* U1.17 (IO9) 空闲 */
#define BOARD_U1_SPARE_IO9 9
/* U1.18 (IO10) 空闲 */
#define BOARD_U1_SPARE_IO10 10
/* U1.19 (IO11) 空闲 */
#define BOARD_U1_SPARE_IO11 11
/* U1.20 (IO12) 空闲 */
#define BOARD_U1_SPARE_IO12 12
/* U1.21 (IO13) 空闲 */
#define BOARD_U1_SPARE_IO13 13
/* U1.22 (IO14) 空闲 */
#define BOARD_U1_SPARE_IO14 14
/* U1.23 (IO21) 空闲 */
#define BOARD_U1_SPARE_IO21 21
/* U1.24 (IO47) 空闲 */
#define BOARD_U1_SPARE_IO47 47
/* U1.25 (IO48) 空闲 */
#define BOARD_U1_SPARE_IO48 48
/* U1.28 (IO35) 空闲 */
#define BOARD_U1_SPARE_IO35 35
/* U1.29 (IO36) 空闲 */
#define BOARD_U1_SPARE_IO36 36
/* U1.30 (IO37) 空闲 */
#define BOARD_U1_SPARE_IO37 37
/* U1.31 (IO38) 空闲 */
#define BOARD_U1_SPARE_IO38 38
/* U1.32 (IO39) 空闲 */
#define BOARD_U1_SPARE_IO39 39
/* U1.33 (IO40) 空闲 */
#define BOARD_U1_SPARE_IO40 40
/* U1.34 (IO41) 空闲 */
#define BOARD_U1_SPARE_IO41 41
/* U1.35 (IO42) 空闲 */
#define BOARD_U1_SPARE_IO42 42
/* U1.38 (IO2) 空闲 */
#define BOARD_U1_SPARE_IO2 2
/* U1.39 (IO1) 空闲 */
#define BOARD_U1_SPARE_IO1 1

/* ---- U1 锁定脚：电源/地/固定功能/规则未覆盖，固件不要驱动 ---- */
/* U1.1 GND [ground]: 网络 GND 是地 */
/* U1.2 3V3 [power]: 网络 3V3 是电源轨 */
/* U1.3 EN [reserved]: 脚名 EN 属芯片固定功能（EN） */
/* U1.13 IO19 [spare]: ESP32-S3/S2 默认 USB D-/D+ */
#define BOARD_U1_LOCKED_IO19 19
/* U1.14 IO20 [spare]: ESP32-S3/S2 默认 USB D-/D+ */
#define BOARD_U1_LOCKED_IO20 20
/* U1.15 IO3 [spare]: ESP32-S3 strap 脚，上电电平参与启动模式选择 */
#define BOARD_U1_LOCKED_IO3 3
/* U1.16 IO46 [spare]: ESP32-S3 strap 脚，上电电平参与启动模式选择 */
#define BOARD_U1_LOCKED_IO46 46
/* U1.26 IO45 [spare]: ESP32-S3 strap 脚，上电电平参与启动模式选择 */
#define BOARD_U1_LOCKED_IO45 45
/* U1.27 IO0 [gpio]: ESP32-S3 strap 脚，上电电平参与启动模式选择 */
#define BOARD_U1_LOCKED_BOOT 0
/* U1.36 RXD0 [reserved]: 网络 U0RXD 属芯片固定外设（U0RXD） */
/* U1.37 TXD0 [reserved]: 网络 U0TXD 属芯片固定外设（U0TXD） */
/* U1.40 GND [ground]: 网络 GND 是地 */
/* U1.41 EPAD [ground]: 网络 GND 是地 */

#endif /* BOARD_BOARD_PINS_H_ */
