/* PIC18F45K22 / XC8 —— 位寻址 SFR 写法。
   LAT 是输出锁存、PORT 是输入、TRIS 是方向，三者指向同一只脚，但寄存器不同。
   固件里混着两种形态：老代码写 PORTAbits.RA2，XC16/XC32 省掉 bits。 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL   LATBbits.LATB3
#define BOARD_U1_BUTTON     PORTAbits.RA2
#define BOARD_U1_I2C_SCL    RC3
#define BOARD_U1_I2C_SDA    PORTCbits.RC4

#endif