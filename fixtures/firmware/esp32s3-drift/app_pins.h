/* 同一份固件，硬件把 LED 从 IO4 改到 IO7 之后没跟着改：
 * LED 还写着 4，会被判 PIN_NUMBER_MISMATCH。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL     4
#define BOARD_U1_BUTTON       5
#define BOARD_U1_I2C_SDA      8
#define BOARD_U1_I2C_SCL      9

/* 有人顺手把 EN 当普通 IO 用，脚名是 EN 但写成了 3 */
#define APP_EN_AS_GPIO        GPIO_NUM_3

/* 同一只脚被两个宏占用 */
#define APP_LED_ALT           4

#endif
