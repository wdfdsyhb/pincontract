# LLM 冲突解释 —— qwen / qwen-plus

- 输入报告：demo/compat/report.json
- 冲突条数：1
- API 返回模型版本：qwen-plus
- 运行版本：pincontract 0.12.0（commit e89717f）
- 时间：2026-12-12T16:23:02

## 模型输出

PIN_NUMBER_MISMATCH  
原理图期望值：schematicPin = "U1.7"，net = "LED_CTRL"  
固件现状：macro = "BOARD_U1_LED_CTRL"，firmwarePin = "4"  
建议动作：把 BOARD_U1_LED_CTRL 改成原理图上的编号 7
