/* EFM32 写错：LED 在 gpioPortA, 5，固件写成 gpioPortB, 5。
 * 逗号式一行里端口与脚号都要改，形态不能变。
 * 本目录配 case5-stm32f103.json，check 应报 1 条 PIN_NUMBER_MISMATCH。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL  gpioPortB, 5
#define BOARD_U1_BUTTON    gpioPortB, 0
#define BOARD_U1_I2C_SCL   gpioPortB, 6
#define BOARD_U1_I2C_SDA   gpioPortB, 7

#endif
