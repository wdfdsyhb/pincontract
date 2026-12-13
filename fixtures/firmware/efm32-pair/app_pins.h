/* Silicon Labs EFM32/EFR32：一只脚写成一个逗号表达式 gpioPortA, 5，
 * 端口与脚号在同一行里，不拆两半。
 * 本目录配 case5-stm32f103.json，check 应 0 差异。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL  gpioPortA, 5
#define BOARD_U1_BUTTON    gpioPortB, 0
#define BOARD_U1_I2C_SCL   gpioPortB, 6
#define BOARD_U1_I2C_SDA   gpioPortB, 7

#endif
