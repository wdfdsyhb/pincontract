/* 厂商 BSP 常见的 board.h 形态：端口半边叫 X_GPIO（不是 X_PORT / X_GPIO_Port）。
   MCUXpresso 的 LPC / Kinetis 系列就是这么生成的。 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL_GPIO     GPIOA
#define BOARD_U1_LED_CTRL_PIN      5
#define BOARD_U1_BUTTON_GPIO       GPIOB
#define BOARD_U1_BUTTON_PIN        0
#define BOARD_U1_I2C_SCL_GPIO      GPIOB
#define BOARD_U1_I2C_SCL_PIN       6
#define BOARD_U1_I2C_SDA_GPIO      GPIOB
#define BOARD_U1_I2C_SDA_PIN       7

#endif