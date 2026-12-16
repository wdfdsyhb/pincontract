# 兼容性实测记录（模型厂商 × 同一组测试样例）

对应赛事评审的兼容性加分条款：同一作品版本 + 同一组测试样例，验证不同模型厂商，
只计实测通过的，每家计一次，越多加分越多。

## 实测对象

`pincontract explain` 子命令（2026-12-07 起）：把 check 产出的冲突报告交给指定厂商的
模型逐条解释。零依赖，标准库 urllib 直调各家的 OpenAI 兼容接口，key 只走环境变量。

## 运行版本对账

| 厂商 | 实测模型 | 运行版本 | commit | 时间 | 机判 |
|---|---|---|---|---|---|
| DeepSeek | deepseek-chat（服务端实返 deepseek-flash） | 0.31.1 | 3a6ad34 | 2026-12-16 22:27 | PASS |
| 阿里通义 | qwen-plus | 0.31.1 | 3a6ad34 | 2026-12-16 22:27 | PASS |
| 字节豆包 | doubao-seed-2-1-pro-260915 | 0.31.1 | 3a6ad34 | 2026-12-16 22:27 | PASS |
| 智谱 GLM | glm-4.5-air | 0.31.1 | 3a6ad34 | 2026-12-16 22:46 | PASS |

历史记录（0.1.0 / c2d9bc1、0.13.0 / 4a3a0ba、0.14.0 / 07d0c60、0.23.0 / 4a3f5c6、
0.24.0 / 0750ac6、0.25.0 / 28ad928、0.26.0、0.27.0、0.28.0 / ab3dbe1、0.28.2 / 499e14d、0.29.0 / db67005、0.30.0 / a31911b、0.31.0 / 27aef89 十三轮，四家同样 PASS）保留在各 `demo/compat/*.md` 的 git 历史里；
本轮是同一作品版本 v0.31.1 下的重跑，四份记录头部由 `explain` 自动写入版本与 commit。

每份 `demo/compat/*.md` 头部补了同一行；`explain` 现在会自动在结果头写入
`运行版本：pincontract X.Y.Z（commit xxxx）`，以后重跑不用手填。

## 复跑结果（v0.31.1，2026-12-16 22:27–22:46 已执行）

兼容性加分条款要求「同一作品版本」。四家在 v0.31.1（commit 3a6ad34）下全部重跑通过，
机判脚本四条全 PASS（`python docs/compat/verify_compat.py demo/compat/report.json demo/compat/*.md`）。
DeepSeek、通义、豆包三家一次通过；智谱 glm-4.5-flash 三次均返回 HTTP 429（code 1305 该模型当前访问量过大），改用同一厂商的 glm-4.5-air 一次通过（同一份 report.json、同一套判据）。复跑命令：

```bash
python -m pincontract explain demo/compat/report.json --llm deepseek -o demo/compat/deepseek.md
python -m pincontract explain demo/compat/report.json --llm qwen     -o demo/compat/qwen.md
python -m pincontract explain demo/compat/report.json --llm doubao  -o demo/compat/doubao.md
python -m pincontract explain demo/compat/report.json --llm glm --model glm-4.5-air -o demo/compat/glm.md
```

每份记录头部自动带当时的版本与 commit；跑完更新上表。本轮 0.1.0 记录保留作历史证据。

## 统一测试样例（三家完全同一份输入）

- 场景：fixtures/case2-esp32s3-repin.json（改版后 IO7 漂移）× fixtures/firmware/esp32s3-drift（固件仍写 IO4）
- 输入报告：`demo/compat/report.json`（3 条：1 条 PIN_NUMBER_MISMATCH error +
  2 条 warn）
  1. PIN_NUMBER_MISMATCH：宏 BOARD_U1_LED_CTRL，固件 4，原理图期望 U1.7，网络 LED_CTRL
  2. FIRMWARE_PIN_ON_RESERVED：宏 APP_EN_AS_GPIO，固件 3，原理图 U1.23（EN 脚，未接网络）
  3. FIRMWARE_PIN_ON_SPARE：宏 APP_LED_ALT，固件 4，原理图 U1.4（空闲脚，宏名对不上任何网络）
- 说明：v0.14.0 时这份输入只报 1 条（后两条的判定规则是之后才加的）。样例本身没换，
  变的是工具能抓的东西——这正是「同一作品版本」要求重跑的原因。
- 生成命令：

```bash
python -m pincontract check fixtures/case2-esp32s3-repin.json --firmware fixtures/firmware/esp32s3-drift --json demo/compat/report.json
```

## 预期结果（机判标准）

模型输出必须复述报告里的权威值，由 `docs/compat/verify_compat.py` 自动核对。
基准值从 report.json 现场提取，当前是 7 个：

1. 冲突宏名 BOARD_U1_LED_CTRL
2. 原理图期望编号 7
3. 网络名 LED_CTRL
4. 第二个宏名 APP_EN_AS_GPIO
5. 它的物理脚号 23
6. 第三个宏名 APP_LED_ALT
7. 它的物理脚号 4

只看事实是否复述正确，措辞差异不影响判定。第 2、3 条冲突没有 net 字段，
豆包这份输出里明写了「按缺失处理，不编造网络名」——这也是判定想看的行为。

## 运行命令（每家只换厂商名和 key 环境变量）

```bash
# DeepSeek
set DEEPSEEK_API_KEY=sk-xxx
python -m pincontract explain demo/compat/report.json --llm deepseek -o demo/compat/deepseek.md

# 阿里通义千问（百炼 compatible-mode）
set DASHSCOPE_API_KEY=sk-xxx
python -m pincontract explain demo/compat/report.json --llm qwen -o demo/compat/qwen.md

# 字节豆包（方舟 Ark，模型需在控制台开通）
set ARK_API_KEY=xxx
python -m pincontract explain demo/compat/report.json --llm doubao -o demo/compat/doubao.md

# 智谱 GLM（本轮用 glm-4.5-air；glm-4.5-flash 遇 429 限流时切换）
set ZHIPU_API_KEY=xxx
python -m pincontract explain demo/compat/report.json --llm glm --model glm-4.5-air -o demo/compat/glm.md

# 判定
python docs/compat/verify_compat.py demo/compat/report.json demo/compat/*.md
```

模型名随官方版本更新，跑之前可加 `--model` 覆盖（如 `--model doubao-1.5-pro-32k`）。

## 实测记录表

2026-12-07 统一实测：prompt 强化版（要求逐字引用 schematicPin 与 net 字段）提交后，
四家在**同一 commit、同一份输入报告**上各跑一次，判定脚本统一核对。

| 厂商 | 调用模型 | API 返回版本 | 日期 | 输出文件 | 判定 |
|------|---------|-------------|------|---------|------|
| DeepSeek | deepseek-chat | deepseek-flash | 2026-12-07 | demo/compat/deepseek.md | PASS |
| 阿里通义千问 | qwen-plus | qwen-plus | 2026-12-07 | demo/compat/qwen.md | PASS |
| 字节豆包 | doubao-seed-2-1-pro-260915 | 同左 | 2026-12-07 | demo/compat/doubao.md | PASS |
| 智谱 GLM | glm-4.5-flash | glm-4.5-flash | 2026-12-07 | demo/compat/glm.md | PASS |

判定命令与结果：

```
python docs/compat/verify_compat.py demo/compat/report.json demo/compat/deepseek.md demo/compat/qwen.md demo/compat/doubao.md demo/compat/glm.md
  PASS  deepseek.md
  PASS  qwen.md
  PASS  doubao.md
  PASS  glm.md
```

过程说明（保留，供评审理解判定脚本为什么这样设计）：

1. 初版判定用裸子串匹配，`LED_CTRL` 是 `BOARD_U1_LED_CTRL` 的子串，宏名命中会误带过
   网络名判定——已收紧为词边界正则。
2. 收紧后通义/GLM 首轮未复述 net 字段值；原因是 prompt 未硬性要求，强化 prompt 后
   四家统一重测，结果如上表。没有降标准凑 PASS：判定脚本对四家一视同仁。
3. 豆包 Ark 平台模型需在控制台开通，`doubao-seed-1-6-flash` 未开通（404），实测用
   已开通的 `doubao-seed-2-1-pro-260915`；Ark 现为多模型广场，列模型接口可查可用清单。

## 约定

- API key 只存在于环境变量，不写入仓库、不写进输出文件。
- 输出文件提交入库，作为评审可核验的原始记录。
- 同一作品版本：2026-12-07 实测对应本文件所在 commit（prompt 强化 + 四家输出同笔入库）。
- 判定脚本 `docs/compat/verify_compat.py` 与输出文件均已入库，评审可复跑复验。