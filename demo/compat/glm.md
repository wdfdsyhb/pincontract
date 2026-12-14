# LLM 冲突解释 —— glm / glm-4.5-flash

- 输入报告：demo/compat/report.json
- 冲突条数：3
- API 返回模型版本：glm-4.5-flash
- 运行版本：pincontract 0.27.0（commit 337a9ca）
- 时间：2026-12-14T17:01:20

## 模型输出

PIN_NUMBER_MISMATCH
原理图期望值——U1.7，LED_CTRL
固件现状——BOARD_U1_LED_CTRL，4
建议动作——把 BOARD_U1_LED_CTRL 改成 7

FIRMWARE_PIN_ON_RESERVED
原理图期望值——U1.23，（未接网络）
固件现状——APP_EN_AS_GPIO，3
建议动作——若这是想复用固定功能脚，明写注释说明；否则换到可分配脚

FIRMWARE_PIN_ON_SPARE
原理图期望值——U1.4，（未接网络）
固件现状——APP_LED_ALT，4
建议动作——确认是有意借用空闲脚就保留（建议注释说明）；否则换到可分配脚或对上网络的宏名
