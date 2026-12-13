/* STC89C52 + Keil C51：引脚用位声明 sbit LED = P1^0; 写，
 * 不是 #define 也没有类型关键字。国内高校单片机课几乎都这么写。
 * 本目录配 case8-stc89.json，check 应 0 差异。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

sbit BOARD_U1_LED_CTRL = P1^0;
sbit BOARD_U1_BUTTON   = P3^2;
sbit BOARD_U1_BUZZER   = P2^3;
sbit BOARD_U1_RELAY    = P0^7;

#endif
