/* 瑞萨 FSP 写错：LED 在 P004，固件写成 BSP_IO_PORT_01_PIN_04。
 * 端口与脚号都得改，且必须保持两位定长——少一个前导零那个宏就不存在。
 * 本目录配 case9-renesas-ra4m1.json，check 应报 1 条 PIN_NUMBER_MISMATCH。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL  BSP_IO_PORT_01_PIN_04
#define BOARD_U1_BUTTON    BSP_IO_PORT_00_PIN_05
#define BOARD_U1_I2C_SDA   BSP_IO_PORT_01_PIN_00
#define BOARD_U1_I2C_SCL   BSP_IO_PORT_01_PIN_01

#endif
