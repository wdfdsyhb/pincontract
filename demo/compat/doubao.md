# LLM 冲突解释 —— doubao / doubao-seed-2-1-pro-260915

- 输入报告：demo/compat/report.json
- 冲突条数：3
- API 返回模型版本：doubao-seed-2-1-pro-260915
- 运行版本：pincontract 0.28.0（commit ab3dbe1）
- 时间：2026-12-15T12:36:18

## 模型输出

1) 冲突类型：`PIN_NUMBER_MISMATCH`
2) 原理图期望值：schematicPin="U1.7"，net="LED_CTRL"
3) 固件现状：macro="BOARD_U1_LED_CTRL"，firmwarePin="4"
4) 建议动作：改宏，fix="把 BOARD_U1_LED_CTRL 改成 7"

1) 冲突类型：`FIRMWARE_PIN_ON_RESERVED`
2) 原理图期望值：schematicPin="U1.23"，net 字段缺失（数据中无网络名，禁止编造）
3) 固件现状：macro="APP_EN_AS_GPIO"，firmwarePin="3"
4) 建议动作：保留该宏则补注释；否则改宏换到可分配脚，fix="若这是想复用固定功能脚，明写注释说明；否则换到可分配脚"

1) 冲突类型：`FIRMWARE_PIN_ON_SPARE`
2) 原理图期望值：schematicPin="U1.4"，net 字段缺失（数据中无网络名，禁止编造）
3) 固件现状：macro="APP_LED_ALT"，firmwarePin="4"
4) 建议动作：有意借用空闲脚则保留并补注释；否则改宏换脚或修改宏名，fix="确认是有意借用空闲脚就保留（建议注释说明）；否则换到可分配脚或对上网络的宏名"
