/* 同上，但四条各差一位：验证 fix 能改 sbit 行且保住分号与注释。
 * 配 case8-stc89.json。
 */
sbit BOARD_U1_LED_CTRL = P1^1;   /* 该改成 P1^0 */
sbit BOARD_U1_BUTTON   = P3^3;
sbit BOARD_U1_BUZZER   = P2^4;
sbit BOARD_U1_RELAY    = P0^6;
