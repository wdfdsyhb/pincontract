/* Arduino / 裸机工程的另一种写法：根本没有 #define，用 const 常量。
 * 扫描器原来只认 #define，这类工程扫出来是空的，报告却显示"0 差异"——
 * 那是最坏的一种绿：什么都没校验，还告诉你没问题。
 *
 * 本目录配 case1-esp32s3-clean.json 用，check 应当 0 差异。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

const uint8_t  BOARD_U1_LED_CTRL = 4;
constexpr int  BOARD_U1_BUTTON   = 5;
static const int BOARD_U1_I2C_SDA = 8;
constexpr uint8_t BOARD_U1_I2C_SCL = 9;

/* 下面三条不该被当成引脚：函数体内局部量、无 const 的普通变量、名字不像引脚 */
inline void blink() {
    const int delayMs = 500;
    int counter = 0;
    (void)counter;
    (void)delayMs;
}

int retry_count = 3;

#endif
