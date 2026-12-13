/* 瑞萨 RA + FSP：引脚常量是 BSP_IO_PORT_00_PIN_04 这种
 * 「两位十进制端口 + 两位十进制脚号」，和符号库里的 P004 是同一只脚。
 * 本目录配 case9-renesas-ra4m1.json，check 应 0 差异。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL  BSP_IO_PORT_00_PIN_04
#define BOARD_U1_BUTTON    BSP_IO_PORT_00_PIN_05
#define BOARD_U1_I2C_SDA   BSP_IO_PORT_01_PIN_00
#define BOARD_U1_I2C_SCL   BSP_IO_PORT_01_PIN_01

#endif
