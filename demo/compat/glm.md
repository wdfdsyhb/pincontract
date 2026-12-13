# LLM 冲突解释 —— glm / glm-4.5-flash

- 输入报告：demo/compat/report.json
- 冲突条数：3
- API 返回模型版本：glm-4.5-flash
- 运行版本：pincontract 0.26.0（commit 7b623a1）
- 时间：2026-12-13T22:56:42

## 模型输出

PIN_NUMBER_MISMATCH
原理图期望值：U1.7 和 LED_CTRL
固件现状：BOARD_U1_LED_CTRL 和 4
建议动作：把 BOARD_U1_LED_CTRL 改成 7

FIRMWARE_PIN_ON_RESERVED
原理图期望值：U1.23 和 未接网络（该脚角色是 spare）
固件现状：APP_EN_AS_GPIO 和 3
建议动作：若这是想复用固定功能脚，明写注释说明；否则换到可分配脚

FIRMWARE_PIN_ON_SPARE
原理图期望值：U1.4 和 未接网络（空闲脚）
固件现状：APP_LED_ALT 和 4
建议动作：确认是有意借用空闲脚就保留（建议注释说明）；否则换到可分配脚或对上网络的宏名
