/* TI SimpleLink / MSP432 / CC13xx：端口那一半写 gpioPortA，
 * 脚号那一半是裸数字（不是 GPIO_PIN_n）。两半必须配成一只脚。
 * 本目录配 case5-stm32f103.json，check 应 0 差异。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL_PORT  gpioPortA
#define BOARD_U1_LED_CTRL_PIN   5
#define BOARD_U1_BUTTON_PORT    gpioPortB
#define BOARD_U1_BUTTON_PIN     0
#define BOARD_U1_I2C_SCL_PORT   gpioPortB
#define BOARD_U1_I2C_SCL_PIN    6
#define BOARD_U1_I2C_SDA_PORT   gpioPortB
#define BOARD_U1_I2C_SDA_PIN    7

#endif
