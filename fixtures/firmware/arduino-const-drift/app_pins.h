/* 同 case2 的板（LED 挪到 IO7），固件是 const 常量写法。
 * fix 原来只认 #define，这类工程报了冲突却一条都改不了。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

const uint8_t BOARD_U1_LED_CTRL = 4;   // 该改成 7
constexpr int BOARD_U1_BUTTON   = 5;
static const int BOARD_U1_I2C_SDA = 8;
constexpr uint8_t BOARD_U1_I2C_SCL = 9;

#endif
