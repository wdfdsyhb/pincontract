/* 同一块板，硬件把 LED 从 RB3 挪到 RB5、按键从 RA2 挪到 RA3。 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL   LATBbits.LATB5
#define BOARD_U1_BUTTON     PORTAbits.RA3
#define BOARD_U1_I2C_SCL    RC3
#define BOARD_U1_I2C_SDA    PORTCbits.RC4

#endif