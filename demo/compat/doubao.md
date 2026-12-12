# LLM 冲突解释 —— doubao / doubao-seed-2-1-pro-260915

- 运行版本：pincontract 0.1.0（commit c2d9bc1，2026-12-07 实测，事后补记）
- 输入报告：demo/compat/report.json
- 冲突条数：1
- API 返回模型版本：doubao-seed-2-1-pro-260915
- 时间：2026-12-07T14:47:16

## 模型输出

1) 冲突类型：PIN_NUMBER_MISMATCH  
2) 原理图期望值：schematicPin="U1.7"，net="LED_CTRL"  
3) 固件现状：macro="BOARD_U1_LED_CTRL"，firmwarePin="4"  
4) 建议动作：改宏，"把 BOARD_U1_LED_CTRL 改成原理图上的编号 7"
