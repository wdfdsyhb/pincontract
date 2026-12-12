/* 板卡版本相关的引脚定义：v1 板 LED 接 IO4，v2 板改接 IO7。
   现场最常见的写法，也是"假绿"和"假红"最容易出现的地方：
   分支求不出来时，工具不该硬报 mismatch，而要说"无法判定活动分支"。 */
#ifndef APP_PINS_H
#define APP_PINS_H

#if BOARD_REV == 1
#define BOARD_U1_LED_CTRL 4
#else
#define BOARD_U1_LED_CTRL 7
#endif

/* 配置形状的名字，不是引脚：不该进扫描，也不该让报告看起来"全绿" */
#define DEBUG_LED 5
#define TAG_PIN 6
#define LED_BAUD_RATE 115200
#define BOARD_REV_LABEL "v1"

/* 网络名声明，值是字符串字面量，不是脚号 */
#define MOTOR_NET "MOTOR"

/* 旧定义被 #undef 掉后重定义，最终值才作数 */
#define BOARD_U1_BUTTON 0
#undef BOARD_U1_BUTTON
#define BOARD_U1_BUTTON 5

#endif
