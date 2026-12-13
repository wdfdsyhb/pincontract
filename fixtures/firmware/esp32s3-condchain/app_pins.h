/* 一块带版本链与功能开关的板：引脚定义被条件编译切成好几支。

   混了现场最常见的五种写法：
   1) #if defined(HW_REV) && HW_REV >= 3  —— 先判存在再比大小
   2) #elif 链，三支以上，最后还有 #else 兜底
   3) 功能开关里再套版本判断（两层嵌套）
   4) 构建系统 -D 传进来的值，源码里给 #ifndef 默认值
   5) 条件块里先 #undef 再重定义，最终值才作数

   这几种写法只要求值器算错一支，报出来就是"这块板接错了线"，
   而实际上是工具没看懂代码。默认值下这份固件与 case1 原理图完全一致。
*/
#ifndef APP_PINS_H
#define APP_PINS_H

/* 构建系统没传时用默认值；传了以 -D 为准 */
#ifndef HW_REV
#define HW_REV 3
#endif
#ifndef FEATURE_LEVEL
#define FEATURE_LEVEL 2
#endif

/* --- 版本链：三支 #elif 加一个 #else --- */
#if defined(HW_REV) && HW_REV >= 3
#define BOARD_U1_LED_CTRL 4
#elif defined(HW_REV) && HW_REV == 2
#define BOARD_U1_LED_CTRL 5
#elif defined(HW_REV) && HW_REV == 1
#define BOARD_U1_LED_CTRL 3
#else
#define BOARD_U1_LED_CTRL 4
#endif

/* --- 两层嵌套：功能开关里再判版本 --- */
#if defined(FEATURE_LEVEL) && FEATURE_LEVEL >= 2
  #if HW_REV >= 3
    #define BOARD_U1_BUTTON 5
  #else
    #define BOARD_U1_BUTTON 4
  #endif
#else
  #define BOARD_U1_BUTTON 5
#endif

/* --- 条件块里先撤下再重定义（条件恒真，只测撤下重定义这一路） --- */
#if defined(HW_REV)
#define BOARD_U1_I2C_SDA 8
#undef BOARD_U1_I2C_SDA
#define BOARD_U1_I2C_SDA 8
#define BOARD_U1_I2C_SCL 9
#endif

#endif
