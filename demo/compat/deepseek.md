# LLM 冲突解释 —— deepseek / deepseek-chat

- 输入报告：demo/compat/report.json
- 冲突条数：3
- API 返回模型版本：deepseek-flash
- 运行版本：pincontract 0.28.1（commit 6c86e53）
- 时间：2026-12-15T13:26:39

## 模型输出

**冲突 1**
1) 冲突类型：PIN_NUMBER_MISMATCH（error）
2) 原理图期望值：schematicPin = "U1.7"，net = "LED_CTRL"
3) 固件现状：macro = "BOARD_U1_LED_CTRL"，firmwarePin = "4"
4) 建议动作：改宏——fix 字段要求"把 BOARD_U1_LED_CTRL 改成 7"

**冲突 2**
1) 冲突类型：FIRMWARE_PIN_ON_RESERVED（warn）
2) 原理图期望值：schematicPin = "U1.23"，net 字段未给出（message 说明该脚未接网络，角色为 spare）
3) 固件现状：macro = "APP_EN_AS_GPIO"，firmwarePin = "3"
4) 建议动作：fix 字段为"若这是想复用固定功能脚，明写注释说明；否则换到可分配脚"——即先确认意图，复用则补注释，否则改宏换脚

**冲突 3**
1) 冲突类型：FIRMWARE_PIN_ON_SPARE（warn）
2) 原理图期望值：schematicPin = "U1.4"，net 字段未给出（message 说明该脚为空闲脚，宏名与任何网络都对不上）
3) 固件现状：macro = "APP_LED_ALT"，firmwarePin = "4"
4) 建议动作：fix 字段为"确认是有意借用空闲脚就保留（建议注释说明）；否则换到可分配脚或对上网络的宏名"——即确认意图后保留并注释，或改宏
