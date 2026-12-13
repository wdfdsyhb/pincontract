/* ARM Mbed OS：引脚宏是 PA_5 这种「端口字母 + 下划线 + 脚号」，
 * 既不是 Pxn 也不是 GPIO_PIN_n。Mbed 官方例程全是这个写法。
 * 本目录配 case5-stm32f103.json，check 应 0 差异。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL  PA_5
#define BOARD_U1_BUTTON    PB_0
#define BOARD_U1_I2C_SCL   PB_6
#define BOARD_U1_I2C_SDA   PB_7

#endif
