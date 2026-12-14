# LLM 冲突解释 —— doubao / doubao-seed-2-1-pro-260915

- 输入报告：demo/compat/report.json
- 冲突条数：3
- API 返回模型版本：doubao-seed-2-1-pro-260915
- 运行版本：pincontract 0.27.0（commit 337a9ca）
- 时间：2026-12-14T17:01:04

## 模型输出

1. 冲突类型：PIN_NUMBER_MISMATCH  
2. 原理图期望值：schematicPin="U1.7"，net="LED_CTRL"  
3. 固件现状：macro="BOARD_U1_LED_CTRL"，firmwarePin="4"  
4. 建议动作：改宏；fix="把 BOARD_U1_LED_CTRL 改成 7"

1. 冲突类型：FIRMWARE_PIN_ON_RESERVED  
2. 原理图期望值：schematicPin="U1.23"；net 字段未提供（message 称“未接网络”）  
3. 固件现状：macro="APP_EN_AS_GPIO"，firmwarePin="3"  
4. 建议动作：按 fix 处理，需要换脚时改宏；fix="若这是想复用固定功能脚，明写注释说明；否则换到可分配脚"

1. 冲突类型：FIRMWARE_PIN_ON_SPARE  
2. 原理图期望值：schematicPin="U1.4"；net 字段未提供（message 称“宏名与任何网络都对不上”）  
3. 固件现状：macro="APP_LED_ALT"，firmwarePin="4"  
4. 建议动作：按 fix 处理，换脚或改名均改宏；fix="确认是有意借用空闲脚就保留（建议注释说明）；否则换到可分配脚或对上网络的宏名"
