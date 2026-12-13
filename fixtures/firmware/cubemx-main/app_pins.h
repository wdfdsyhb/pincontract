/* CubeMX 生成的 main.h 写法：后缀是 _Pin 与 _GPIO_Port（不是 _PIN/_PORT）。
 * 旧版只认 _PORT/_PIN，整类 CubeMX 工程一个脚都配不上。
 * 本目录配 case5-stm32f103.json，check 应 0 差异。
 */
#ifndef __MAIN_H
#define __MAIN_H

#define BOARD_U1_LED_CTRL_Pin        GPIO_PIN_5
#define BOARD_U1_LED_CTRL_GPIO_Port  GPIOA
#define BOARD_U1_BUTTON_Pin          GPIO_PIN_0
#define BOARD_U1_BUTTON_GPIO_Port    GPIOB
#define BOARD_U1_I2C_SCL_Pin         GPIO_PIN_6
#define BOARD_U1_I2C_SCL_GPIO_Port   GPIOB
#define BOARD_U1_I2C_SDA_Pin         GPIO_PIN_7
#define BOARD_U1_I2C_SDA_GPIO_Port   GPIOB

#endif
