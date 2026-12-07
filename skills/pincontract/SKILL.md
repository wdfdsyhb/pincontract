---
name: pincontract
description: 固件-硬件引脚契约工具。从嘉立创EDA专业版原理图快照生成固件引脚头文件（gen）、反查固件漂移（check）、就地修复（fix）、让大模型解释冲突（explain）。当用户提到画板/固件引脚对不上、改了原理图要同步代码、生成 board_pins.h、检查引脚冲突时使用。
---

# pincontract：引脚契约工作流

给 agent 的操作指南。工具本体是零依赖 Python CLI，仓库根目录运行。

## 什么时候用

- 画完原理图要生成固件引脚头文件（别再手抄引脚表）
- 原理图改版后要核对固件有没有跟上（改图没改代码是打板事故的头号来源）
- 出板前要抓多主控抢线（两个 MCU 同时驱动一条 I2C）
- 固件里的引脚宏写错了要修，又怕改坏风格

## 四步工作流

### 1. 采集快照（需要打开中的嘉立创EDA专业版 + easyeda CLI daemon）

```bash
python capture.py --project <工程名> --rules fixtures/pin-rules.json --header out/board_pins.h
```

内部走 `easyeda sch read` 读制造网表（与官方 sch check 同源，非几何猜测）。
没有 EDA 环境时跳过此步，直接用现成快照 JSON（格式照抄 sch read 返回）。

### 2. 生成 / 检测

```bash
python -m pincontract gen <快照>.json -o out/board_pins.h --markdown out/pins.md   # 退出码 0
python -m pincontract check <快照>.json --firmware <固件目录或文件>                  # 0=干净 1=输入错 2=有冲突
```

check 输出逐条冲突：代号 / 位置 / 原因 / 修复建议。**退出码 2 是有价值的失败**，
CI 里用 `|| true` 接住后读 --json 报告，别当崩溃处理。

### 3. 修复（先 dry-run 再 apply）

```bash
python -m pincontract fix <快照>.json --firmware <固件>            # 只打印 diff
python -m pincontract fix <快照>.json --firmware <固件> --apply    # 真写回，保持原宏写法
python -m pincontract check <快照>.json --firmware <固件>          # 复查应为 0 差异
```

### 4. 让大模型解释冲突（可选）

```bash
python -m pincontract check <快照>.json --firmware <固件> --json out/report.json
python -m pincontract explain out/report.json --llm deepseek -o out/explain.md
```

预设 deepseek / qwen / doubao / glm，key 走环境变量（DEEPSEEK_API_KEY 等），不落盘。

## 硬边界

- 网表静音（netlistAvailable=false）时工具拒绝出结论——此时 net 全是 null，别绕过它手工编结论。
- 推导不出编号的脚在 unresolved 里留空，工具不猜；agent 也别替它猜。
- 快照 JSON 是唯一事实来源；改判据改 fixtures/pin-rules.json，不改生成物。
- 完整案例与异常证据见 docs/CASES.md；能力四要素见 docs/CAPABILITY.md。
