# LLM 冲突解释 —— doubao / doubao-seed-2-1-pro-260915

- 输入报告：demo/compat/report.json
- 冲突条数：1
- API 返回模型版本：doubao-seed-2-1-pro-260915
- 运行版本：pincontract 0.14.0（commit 07d0c60）
- 时间：2026-12-12T18:56:51

## 模型输出

1) 冲突类型：PIN_NUMBER_MISMATCH
2) 原理图期望值：schematicPin="U1.7"，net="LED_CTRL"
3) 固件现状：macro="BOARD_U1_LED_CTRL"，firmwarePin="4"
4) 建议动作：改宏，把 BOARD_U1_LED_CTRL 改成原理图上的编号 7
