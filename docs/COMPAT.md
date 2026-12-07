# 兼容性实测记录（模型厂商 × 同一组测试样例）

对应赛事评审的兼容性加分条款：同一作品版本 + 同一组测试样例，验证不同模型厂商，
只计实测通过的，每家计一次，越多加分越多。

## 实测对象

`pincontract explain` 子命令（2026-12-07 起）：把 check 产出的冲突报告交给指定厂商的
模型逐条解释。零依赖，标准库 urllib 直调各家的 OpenAI 兼容接口，key 只走环境变量。

## 统一测试样例（三家完全同一份输入）

- 场景：fixtures/case2-esp32s3-repin.json（改版后 IO7 漂移）× fixtures/firmware/esp32s3-drift（固件仍写 IO4）
- 输入报告：`demo/compat/report.json`（1 条 PIN_NUMBER_MISMATCH error：
  宏 BOARD_U1_LED_CTRL，固件 4，原理图期望 U1.7，网络 LED_CTRL）
- 生成命令：

```bash
python -m pincontract check fixtures/case2-esp32s3-repin.json --firmware fixtures/firmware/esp32s3-drift --json demo/compat/report.json
```

## 预期结果（机判标准）

模型输出必须复述报告里的权威值，由 `docs/compat/verify_compat.py` 自动核对：

1. 提到冲突宏名 BOARD_U1_LED_CTRL
2. 包含原理图期望编号 7
3. 包含网络名 LED_CTRL
4. 给出修复方向（改宏 / 改原理图）

只看事实是否复述正确，措辞差异不影响判定。

## 运行命令（每家只换厂商名和 key 环境变量）

```bash
# DeepSeek
set DEEPSEEK_API_KEY=sk-xxx
python -m pincontract explain demo/compat/report.json --llm deepseek -o demo/compat/deepseek.md

# 阿里通义千问（百炼 compatible-mode）
set DASHSCOPE_API_KEY=sk-xxx
python -m pincontract explain demo/compat/report.json --llm qwen -o demo/compat/qwen.md

# 字节豆包（方舟 Ark）
set ARK_API_KEY=xxx
python -m pincontract explain demo/compat/report.json --llm doubao -o demo/compat/doubao.md

# 智谱 GLM（附带验证，glm-4.5-flash 免费档）
set ZHIPU_API_KEY=xxx
python -m pincontract explain demo/compat/report.json --llm glm -o demo/compat/glm.md

# 判定
python docs/compat/verify_compat.py demo/compat/report.json demo/compat/*.md
```

模型名随官方版本更新，跑之前可加 `--model` 覆盖（如 `--model doubao-1.5-pro-32k`）。

## 实测记录表

| 厂商 | 模型版本 | 日期 | 输出文件 | 判定 |
|------|---------|------|---------|------|
| DeepSeek | 待实测（deepseek-chat） | - | demo/compat/deepseek.md | - |
| 阿里通义千问 | 待实测（qwen-plus） | - | demo/compat/qwen.md | - |
| 字节豆包 | 待实测（doubao-seed-1-6-flash） | - | demo/compat/doubao.md | - |
| 智谱 GLM | 待实测（glm-4.5-flash） | - | demo/compat/glm.md | - |

实测通过后本表逐行补：实际模型版本、运行日期、判定 PASS/FAIL、关键输出摘录。

## 约定

- API key 只存在于环境变量，不写入仓库、不写进输出文件。
- 输出文件提交入库，作为评审可核验的原始记录。
- 同一作品版本：以本节命令跑时的 git commit 为准，实测记录里注明 commit 号。
