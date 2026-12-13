/* Mbed 写错：LED 在 PA5，固件写成 PA_4（端口与脚号各错一处，验 fix 两处都改）。
 * 本目录配 case5-stm32f103.json，check 应报 1 条 PIN_NUMBER_MISMATCH。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL  PA_4
#define BOARD_U1_BUTTON    PB_0
#define BOARD_U1_I2C_SCL   PB_6
#define BOARD_U1_I2C_SDA   PB_7

#endif
