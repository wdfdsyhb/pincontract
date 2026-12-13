/* 沁恒 CH32 与 STM32 老标准外设库（SPL）的写法：GPIO_Pin_5 是驼峰，
 * 不是 HAL 的 GPIO_PIN_5。只认下划线式会让整类工程一个脚都配不上。
 * 端口与脚号分两条宏写，必须同文件同 BASE 才配——单边不猜。
 *
 * 本目录配 case5-stm32f103.json 用，check 应当 0 差异。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL_PORT   GPIOA
#define BOARD_U1_LED_CTRL_PIN    GPIO_Pin_5

#define BOARD_U1_BUTTON_PORT     GPIOB
#define BOARD_U1_BUTTON_PIN      GPIO_Pin_0

#define BOARD_U1_I2C_SCL_PORT    GPIOB
#define BOARD_U1_I2C_SCL_PIN     GPIO_Pin_6

#define BOARD_U1_I2C_SDA_PORT    GPIOB
#define BOARD_U1_I2C_SDA_PIN     GPIO_Pin_7

#endif
