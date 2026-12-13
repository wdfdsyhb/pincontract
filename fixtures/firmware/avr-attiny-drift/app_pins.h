/* case5 那张 STM32 图，固件却按 AVR 寄存器风格写，而且每只脚都差一号。
 * fix 必须能改，而且只能换数字、不能把 PORTA 改成 PINA：
 * PORT 是输出寄存器、PIN 是输入寄存器、DDR 是方向寄存器，换前缀等于改代码语义。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL   PORTA4
#define BOARD_U1_BUTTON     PINB1
#define BOARD_U1_I2C_SCL    DDRB5
#define BOARD_U1_I2C_SDA    PORTB6

#endif
