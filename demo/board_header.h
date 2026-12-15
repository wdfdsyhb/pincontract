/*
 * board_header.h
 * 由 pincontract 从嘉立创EDA原理图网表生成的【排针侧】接线契约 —— 请勿手改。
 *
 * 工程: snapshot-3page-pcb    图页: 3 页合并
 * 快照: 2421012f4b72b78c  生成于: 2026-12-15T04:33:01+00:00
 *
 * 这块板没有主控（或者是载板/扩展板），对外接口是排针。
 * 本文件说明每根网络落在哪个排针脚上、方向是什么，由外部主控去接 GPIO。
 * 脚号不在这里给 —— 它取决于你用哪块主控、怎么排布，本工具不猜。
 *
 * 重新生成:
 *   python -m pincontract capture --project snapshot-3page-pcb --out snapshot.json
 *   python -m pincontract header snapshot.json --out board_header.h
 */

#ifndef BOARD_HEADER_H
#define BOARD_HEADER_H

/* ---------- 对外网络（外部主控需要驱动/采样的） ---------- */
#define BOARD_NET_AMP_SD  "AMP_SD"
#define BOARD_NET_AMP_SD_DIR  UNKNOWN
#define BOARD_NET_AMP_SD_ON  "J2.3,U1.15"
   /* unknown / 规则表没有匹配到方向线索，需人判 */

#define BOARD_NET_DS_DQ  "DS_DQ"
#define BOARD_NET_DS_DQ_DIR  UNKNOWN
#define BOARD_NET_DS_DQ_ON  "J6.3,U1.8"
   /* unknown / 规则表没有匹配到方向线索，需人判 */

#define BOARD_NET_I2C_SCL  "I2C_SCL"
#define BOARD_NET_I2C_SCL_DIR  BIDIR
#define BOARD_NET_I2C_SCL_ON  "J13.4,U2.5"
   /* bidir / 网络名指向双向/总线信号，方向由外设模式决定  板内: U10.8,U11.6,U8.7,U9.3 */

#define BOARD_NET_I2C_SDA  "I2C_SDA"
#define BOARD_NET_I2C_SDA_DIR  BIDIR
#define BOARD_NET_I2C_SDA_ON  "J13.3,U2.4"
   /* bidir / 网络名指向双向/总线信号，方向由外设模式决定  板内: U10.7,U11.4,U8.8,U9.4 */

#define BOARD_NET_I2S_BCLK  "I2S_BCLK"
#define BOARD_NET_I2S_BCLK_DIR  UNKNOWN
#define BOARD_NET_I2S_BCLK_ON  "J2.6,J3.4,U1.5"
   /* unknown / 规则表没有匹配到方向线索，需人判 */

#define BOARD_NET_I2S_DIN  "I2S_DIN"
#define BOARD_NET_I2S_DIN_DIR  UNKNOWN
#define BOARD_NET_I2S_DIN_ON  "J3.3,U1.12"
   /* unknown / 规则表没有匹配到方向线索，需人判 */

#define BOARD_NET_I2S_DOUT  "I2S_DOUT"
#define BOARD_NET_I2S_DOUT_DIR  UNKNOWN
#define BOARD_NET_I2S_DOUT_ON  "J2.5,U1.7"
   /* unknown / 规则表没有匹配到方向线索，需人判 */

#define BOARD_NET_I2S_WS  "I2S_WS"
#define BOARD_NET_I2S_WS_DIR  UNKNOWN
#define BOARD_NET_I2S_WS_ON  "J2.7,J3.5,U1.6"
   /* unknown / 规则表没有匹配到方向线索，需人判 */

#define BOARD_NET_LCD_BL  "LCD_BL"
#define BOARD_NET_LCD_BL_DIR  OUTPUT
#define BOARD_NET_LCD_BL_ON  "J4.8,U2.18"
   /* output / 网络名指向指示/背光类负载 */

#define BOARD_NET_LCD_CS  "LCD_CS"
#define BOARD_NET_LCD_CS_DIR  BIDIR
#define BOARD_NET_LCD_CS_ON  "J4.7,U1.16"
   /* bidir / 网络名指向双向/总线信号，方向由外设模式决定 */

#define BOARD_NET_LCD_DC  "LCD_DC"
#define BOARD_NET_LCD_DC_DIR  UNKNOWN
#define BOARD_NET_LCD_DC_ON  "J4.6,U1.19"
   /* unknown / 规则表没有匹配到方向线索，需人判 */

#define BOARD_NET_LCD_MOSI  "LCD_MOSI"
#define BOARD_NET_LCD_MOSI_DIR  BIDIR
#define BOARD_NET_LCD_MOSI_ON  "J4.4,U1.17"
   /* bidir / 网络名指向双向/总线信号，方向由外设模式决定  板内: J9.3 */

#define BOARD_NET_LCD_RST  "LCD_RST"
#define BOARD_NET_LCD_RST_DIR  UNKNOWN
#define BOARD_NET_LCD_RST_ON  "J4.5,U1.20"
   /* unknown / 规则表没有匹配到方向线索，需人判 */

#define BOARD_NET_LCD_SCK  "LCD_SCK"
#define BOARD_NET_LCD_SCK_DIR  BIDIR
#define BOARD_NET_LCD_SCK_ON  "J4.3,U1.18"
   /* bidir / 网络名指向双向/总线信号，方向由外设模式决定  板内: J9.5 */

#define BOARD_NET_LED_DIN  "LED_DIN"
#define BOARD_NET_LED_DIN_DIR  OUTPUT
#define BOARD_NET_LED_DIN_ON  "U1.11"
   /* output / 网络名指向指示/背光类负载 */

#define BOARD_NET_LIGHT_AO  "LIGHT_AO"
#define BOARD_NET_LIGHT_AO_DIR  UNKNOWN
#define BOARD_NET_LIGHT_AO_ON  "J7.3,U1.4"
   /* unknown / 规则表没有匹配到方向线索，需人判 */

#define BOARD_NET_RADAR_OUT  "RADAR_OUT"
#define BOARD_NET_RADAR_OUT_DIR  UNKNOWN
#define BOARD_NET_RADAR_OUT_ON  "U2.9"
   /* unknown / 规则表没有匹配到方向线索，需人判  板内: J5.1 */

#define BOARD_NET_RADAR_RX  "RADAR_RX"
#define BOARD_NET_RADAR_RX_DIR  BIDIR
#define BOARD_NET_RADAR_RX_ON  "U2.7"
   /* bidir / 网络名指向双向/总线信号，方向由外设模式决定  板内: J5.3 */

#define BOARD_NET_RADAR_TX  "RADAR_TX"
#define BOARD_NET_RADAR_TX_DIR  BIDIR
#define BOARD_NET_RADAR_TX_ON  "U2.8"
   /* bidir / 网络名指向双向/总线信号，方向由外设模式决定  板内: J5.2 */

#define BOARD_NET_SD_CS  "SD_CS"
#define BOARD_NET_SD_CS_DIR  BIDIR
#define BOARD_NET_SD_CS_ON  "U2.17"
   /* bidir / 网络名指向双向/总线信号，方向由外设模式决定  板内: J9.2 */

#define BOARD_NET_SD_MISO  "SD_MISO"
#define BOARD_NET_SD_MISO_DIR  BIDIR
#define BOARD_NET_SD_MISO_ON  "U2.6"
   /* bidir / 网络名指向双向/总线信号，方向由外设模式决定  板内: J9.7 */

#define BOARD_NET_STOP_KEY  "STOP_KEY"
#define BOARD_NET_STOP_KEY_DIR  INPUT
#define BOARD_NET_STOP_KEY_ON  "U1.9"
   /* input / 网络名指向人机输入/反馈  板内: SW3.1 */


/* ---------- 排针脚位（脚上挂的是哪根网络） ---------- */
/* J1 — KF301-5.0-2P  5.00mm */
#define BOARD_J1_PIN1  "5V_IN"  /* power */
#define BOARD_J1_PIN2  "GND"  /* ground */

/* J2 — PZ254V-11-07P  2.54mm */
#define BOARD_J2_PIN1  "5V"  /* power */
#define BOARD_J2_PIN2  "GND"  /* ground */
#define BOARD_J2_PIN3  "AMP_SD"
#define BOARD_J2_PIN4  "NC"  /* nc */
#define BOARD_J2_PIN5  "I2S_DOUT"
#define BOARD_J2_PIN6  "I2S_BCLK"
#define BOARD_J2_PIN7  "I2S_WS"

/* J3 — PZ254V-11-06P  2.54mm */
#define BOARD_J3_PIN1  "3V3"  /* power */
#define BOARD_J3_PIN2  "GND"  /* ground */
#define BOARD_J3_PIN3  "I2S_DIN"
#define BOARD_J3_PIN4  "I2S_BCLK"
#define BOARD_J3_PIN5  "I2S_WS"
#define BOARD_J3_PIN6  "GND"  /* ground */

/* J4 — CS-1165SDIG-1*8/Y/H8.5/PA6T  2.54mm */
#define BOARD_J4_PIN1  "GND"  /* ground */
#define BOARD_J4_PIN2  "3V3"  /* power */
#define BOARD_J4_PIN3  "LCD_SCK"
#define BOARD_J4_PIN4  "LCD_MOSI"
#define BOARD_J4_PIN5  "LCD_RST"
#define BOARD_J4_PIN6  "LCD_DC"
#define BOARD_J4_PIN7  "LCD_CS"
#define BOARD_J4_PIN8  "LCD_BL"

/* J6 — PZ254V-11-03P  2.54mm */
#define BOARD_J6_PIN1  "GND"  /* ground */
#define BOARD_J6_PIN2  "3V3"  /* power */
#define BOARD_J6_PIN3  "DS_DQ"

/* J7 — PZ254V-11-03P  2.54mm */
#define BOARD_J7_PIN1  "GND"  /* ground */
#define BOARD_J7_PIN2  "3V3"  /* power */
#define BOARD_J7_PIN3  "LIGHT_AO"

/* J12 — ={Manufacturer Part}  2.00mm */
#define BOARD_J12_PIN1  "BAT"  /* power */
#define BOARD_J12_PIN2  "NC"  /* nc */
#define BOARD_J12_PIN3  "GND"  /* ground */

/* J13 — ={Manufacturer Part}  2.54mm */
#define BOARD_J13_PIN1  "3V3"  /* power */
#define BOARD_J13_PIN2  "GND"  /* ground */
#define BOARD_J13_PIN3  "I2C_SDA"
#define BOARD_J13_PIN4  "I2C_SCL"

/* U1 — CS-1165SDIG-1*22  2.54mm */
#define BOARD_U1_PIN01  "3V3"  /* power */
#define BOARD_U1_PIN02  "3V3"  /* power */
#define BOARD_U1_PIN03  "NC"  /* nc */
#define BOARD_U1_PIN04  "LIGHT_AO"
#define BOARD_U1_PIN05  "I2S_BCLK"
#define BOARD_U1_PIN06  "I2S_WS"
#define BOARD_U1_PIN07  "I2S_DOUT"
#define BOARD_U1_PIN08  "DS_DQ"
#define BOARD_U1_PIN09  "STOP_KEY"
#define BOARD_U1_PIN10  "NC"  /* nc */
#define BOARD_U1_PIN11  "LED_DIN"
#define BOARD_U1_PIN12  "I2S_DIN"
#define BOARD_U1_PIN13  "NC"  /* nc */
#define BOARD_U1_PIN14  "NC"  /* nc */
#define BOARD_U1_PIN15  "AMP_SD"
#define BOARD_U1_PIN16  "LCD_CS"
#define BOARD_U1_PIN17  "LCD_MOSI"
#define BOARD_U1_PIN18  "LCD_SCK"
#define BOARD_U1_PIN19  "LCD_DC"
#define BOARD_U1_PIN20  "LCD_RST"
#define BOARD_U1_PIN21  "5V"  /* power */
#define BOARD_U1_PIN22  "GND"  /* ground */

/* U2 — CS-1165SDIG-1*22  2.54mm */
#define BOARD_U2_PIN01  "GND"  /* ground */
#define BOARD_U2_PIN02  "NC"  /* nc */
#define BOARD_U2_PIN03  "NC"  /* nc */
#define BOARD_U2_PIN04  "I2C_SDA"
#define BOARD_U2_PIN05  "I2C_SCL"
#define BOARD_U2_PIN06  "SD_MISO"
#define BOARD_U2_PIN07  "RADAR_RX"
#define BOARD_U2_PIN08  "RADAR_TX"
#define BOARD_U2_PIN09  "RADAR_OUT"
#define BOARD_U2_PIN10  "NC"  /* nc */
#define BOARD_U2_PIN11  "NC"  /* nc */
#define BOARD_U2_PIN12  "NC"  /* nc */
#define BOARD_U2_PIN13  "NC"  /* nc */
#define BOARD_U2_PIN14  "NC"  /* nc */
#define BOARD_U2_PIN15  "NC"  /* nc */
#define BOARD_U2_PIN16  "NC"  /* nc */
#define BOARD_U2_PIN17  "SD_CS"
#define BOARD_U2_PIN18  "LCD_BL"
#define BOARD_U2_PIN19  "NC"  /* nc */
#define BOARD_U2_PIN20  "NC"  /* nc */
#define BOARD_U2_PIN21  "GND"  /* ground */
#define BOARD_U2_PIN22  "NC"  /* nc */

/* ---------- 板内自足网络（不引到排针，无需外部驱动） ---------- */
/*   KEY  <- SW2.1,U3.5 */
/*   SW_NODE  <- U3.7 */

#endif /* BOARD_HEADER_H */
