/* nRF52840 + Zephyr：引脚不写 P0.04，写 NRF_GPIO_PIN_MAP(port, pin)。
 * 同一只脚还有 P0.4 这种少一位的写法，工具要能对上。
 * 本目录配 case7-nrf52840.json，check 应 0 差异。
 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL   NRF_GPIO_PIN_MAP(0, 4)
#define BOARD_U1_BUTTON     NRF_PIN(0, 5)
#define BOARD_U1_I2C_SDA    P0.26
#define BOARD_U1_I2C_SCL    P0.27

#endif
