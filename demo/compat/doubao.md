# LLM 冲突解释 —— doubao / doubao-seed-2-1-pro-260915

- 输入报告：demo/compat/report.json
- 冲突条数：3
- API 返回模型版本：doubao-seed-2-1-pro-260915
- 运行版本：pincontract 0.23.0（commit 66033d0）
- 时间：2026-12-13T16:22:25

## 模型输出

处理步骤：逐条引用原始字段；第 2、3 条数据未提供 `net` 字段，按缺失处理，不编造网络名。

1.  
冲突类型：`PIN_NUMBER_MISMATCH`  
原理图期望值——`schematicPin="U1.7"`，`net="LED_CTRL"`  
固件现状——`macro="BOARD_U1_LED_CTRL"`，`firmwarePin="4"`  
建议动作——`fix="把 BOARD_U1_LED_CTRL 改成 7"`

2.  
冲突类型：`FIRMWARE_PIN_ON_RESERVED`  
原理图期望值——`schematicPin="U1.23"`，`net` 字段缺失（原始数据未提供网络名）  
固件现状——`macro="APP_EN_AS_GPIO"`，`firmwarePin="3"`  
建议动作——`fix="若这是想复用固定功能脚，明写注释说明；否则换到可分配脚"`

3.  
冲突类型：`FIRMWARE_PIN_ON_SPARE`  
原理图期望值——`schematicPin="U1.4"`，`net` 字段缺失（原始数据未提供网络名）  
固件现状——`macro="APP_LED_ALT"`，`firmwarePin="4"`  
建议动作——`fix="确认是有意借用空闲脚就保留（建议注释说明）；否则换到可分配脚或对上网络的宏名"`
