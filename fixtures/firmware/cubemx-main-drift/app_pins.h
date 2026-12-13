/* 同上，但端口与脚号各挪一格：验证 fix 只改编号、保留 _Pin/_GPIO_Port 后缀。
 * 配 case5-stm32f103.json。
 */
#define BOARD_U1_LED_CTRL_Pin        GPIO_PIN_6
#define BOARD_U1_LED_CTRL_GPIO_Port  GPIOB
