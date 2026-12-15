# LLM 冲突解释 —— qwen / qwen-plus

- 输入报告：demo/compat/report.json
- 冲突条数：3
- API 返回模型版本：qwen-plus
- 运行版本：pincontract 0.30.0（commit a31911b）
- 时间：2026-12-15T20:45:13

## 模型输出

PIN_NUMBER_MISMATCH  
原理图期望值：schematicPin="U1.7"，net="LED_CTRL"  
固件现状：macro="BOARD_U1_LED_CTRL"，firmwarePin="4"  
建议动作：把 BOARD_U1_LED_CTRL 改成 7  

FIRMWARE_PIN_ON_RESERVED  
原理图期望值：schematicPin="U1.23"，net 未定义（该脚未接网络）  
固件现状：macro="APP_EN_AS_GPIO"，firmwarePin="3"  
建议动作：若这是想复用固定功能脚，明写注释说明；否则换到可分配脚  

FIRMWARE_PIN_ON_SPARE  
原理图期望值：schematicPin="U1.4"，net 未定义（该脚未接网络）  
固件现状：macro="APP_LED_ALT"，firmwarePin="4"  
建议动作：确认是有意借用空闲脚就保留（建议注释说明）；否则换到可分配脚或对上网络的宏名
