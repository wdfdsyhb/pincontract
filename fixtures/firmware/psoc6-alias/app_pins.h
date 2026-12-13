/* ModusToolbox 的 BSP 宏：端口是一个别名（CYBSP_LED_PORT 指向 GPIOA 之类），
   本工具看不到它的定义，所以这一半认不出。 */
#ifndef APP_PINS_H
#define APP_PINS_H

#define BOARD_U1_LED_CTRL_PORT     CYBSP_LED_PORT
#define BOARD_U1_LED_CTRL_PIN      5
#define BOARD_U1_BUTTON_PORT       CYBSP_SW_PORT
#define BOARD_U1_BUTTON_PIN        0

#endif
