# LLM 冲突解释 —— doubao / doubao-seed-2-1-pro-260915

- 输入报告：demo/compat/report.json
- 冲突条数：3
- API 返回模型版本：doubao-seed-2-1-pro-260915
- 运行版本：pincontract 0.28.2（commit 7da70fc）
- 时间：2026-12-15T14:44:18

## 模型输出

### 冲突 1

1) 冲突类型：`PIN_NUMBER_MISMATCH`  
2) 原理图期望值——`schematicPin`：`U1.7`；`net`：`LED_CTRL`  
3) 固件现状——`macro`：`APP_U1_LED_CTRL` 不存在，实际为 `BOARD_U1_LED_CTRL`；`firmwarePin`：`4`  
4) 建议动作：把 `BOARD_U1_LED_CTRL` 改成 `7`

### 冲突 2

1) 冲突类型：`FIRMWARE_PIN_ON_RESERVED`  
2) 原理图期望值——`schematicPin`：`U1.23`；`net`：本条数据未提供 `net` 字段  
3) 固件现状——`macro`：`APP_EN_AS_GPIO`；`firmwarePin`：`3`  
4) 建议动作：若这是想复用固定功能脚，明写注释说明；否则换到可分配脚

### 冲突 3

1) 冲突类型：`FIRMWARE_PIN_ON_SPARE`  
2) 原理图期望值——`schematicPin`：`U1.4`；`net`：本条数据未提供 `net` 字段  
3) 固件现状——`macro`：`APP_LED_ALT`；`firmwarePin`：`4`  
4) 建议动作：确认是有意借用空闲脚就保留（建议注释说明）；否则换到可分配脚或对上网络的宏名
