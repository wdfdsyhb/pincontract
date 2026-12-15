# LLM 冲突解释 —— doubao / doubao-seed-2-1-pro-260915

- 输入报告：demo/compat/report.json
- 冲突条数：3
- API 返回模型版本：doubao-seed-2-1-pro-260915
- 运行版本：pincontract 0.28.1（commit 6c86e53）
- 时间：2026-12-15T13:27:07

## 模型输出

1. 冲突类型：PIN_NUMBER_MISMATCH  
原理图期望值：schematicPin="U1.7"，net="LED_CTRL"  
固件现状：macro="BOARD_U1_LED_CTRL"，firmwarePin="4"  
建议动作：改宏；把 BOARD_U1_LED_CTRL 改成 7。

2. 冲突类型：FIRMWARE_PIN_ON_RESERVED  
原理图期望值：schematicPin="U1.23"；net 字段在原始数据中缺失，未提供可引用值  
固件现状：macro="APP_EN_AS_GPIO"，firmwarePin="3"  
建议动作：按 fix 字段处理：若这是想复用固定功能脚，明写注释说明；否则换到可分配脚；即补注释或改宏，不改原理图。

3. 冲突类型：FIRMWARE_PIN_ON_SPARE  
原理图期望值：schematicPin="U1.4"；net 字段在原始数据中缺失，未提供可引用值  
固件现状：macro="APP_LED_ALT"，firmwarePin="4"  
建议动作：按 fix 字段处理：确认是有意借用空闲脚就保留（建议注释说明）；否则换到可分配脚或对上网络的宏名；即保留并补注释或改宏/宏名，不改原理图。
