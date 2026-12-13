/* TI SimpleLink 写错端口与脚号：LED 接在 PA5，固件写成 gpioPortB + 4。
 * 两半都得改，且 fix 不能把两行合并成一行——那是生成器下次要覆盖的东西。
 * 本目录配 case5-stm32f103.json，check 应报 1 条 PIN_NUMBER_MISMATCH。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL_PORT  gpioPortB
#define BOARD_U1_LED_CTRL_PIN   4
#define BOARD_U1_BUTTON_PORT    gpioPortB
#define BOARD_U1_BUTTON_PIN     0
#define BOARD_U1_I2C_SCL_PORT   gpioPortB
#define BOARD_U1_I2C_SCL_PIN    6
#define BOARD_U1_I2C_SDA_PORT   gpioPortB
#define BOARD_U1_I2C_SDA_PIN    7

#endif
