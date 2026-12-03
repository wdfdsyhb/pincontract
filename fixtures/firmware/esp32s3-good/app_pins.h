/* 固件侧手写的引脚定义（模拟"改了原理图但固件没跟上"之前的正常状态）。
 * 对应 fixtures/case1-esp32s3-clean.json。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL     4
#define BOARD_U1_BUTTON       5
#define BOARD_U1_I2C_SDA      8
#define BOARD_U1_I2C_SCL      9

#define APP_LED_GPIO          (gpio_num_t)BOARD_U1_LED_CTRL
#define APP_BUTTON_GPIO       GPIO_NUM_5

#define APP_I2C_TIMEOUT_MS    1000
#define APP_LOG_TAG           "app"

#endif
