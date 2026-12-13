/* ATtiny/ATmega 工程的惯写：寄存器名当引脚号（PORTA5 / PINB0 / DDRB6）。
 * 三种前缀语义不同——PORT 是输出寄存器、PIN 是输入寄存器、DDR 是方向寄存器，
 * 但指向同一只物理脚，所以都归一成 PA5 / PB0 这种端口名。
 * 固件写 PORTxn 还是 Pxn 是风格问题，工具不该因此认不出。
 *
 * 本目录配 case5-stm32f103.json 用：脚位与那张图一致，check 应当 0 差异。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL   PORTA5
#define BOARD_U1_BUTTON     PINB0
#define BOARD_U1_I2C_SCL    DDRB6
#define BOARD_U1_I2C_SDA    PORTB7

/* 裸端口名是整只 8 位端口，不是某只脚——不能当引脚收，但也不能静默吞掉 */
#define LED_PORT            PORTB

#endif
