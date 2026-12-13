---
name: pincontract
description: 固件-硬件引脚契约工具。从嘉立创EDA专业版原理图快照生成固件引脚头文件（gen）、反查固件漂移（check）、就地修复（fix）、让大模型解释冲突（explain）。当用户提到画板/固件引脚对不上、改了原理图要同步代码、生成 board_pins.h、检查引脚冲突时使用。
---

# pincontract：引脚契约工作流

给 agent 的操作指南。工具本体是零依赖 Python CLI（`pip install .` 后任何目录都能跑）。
**优先走 MCP**：`pincontract mcp` 起 stdio server，Agent 直接调七个工具，
不用自己拼命令行、不用解析终端表格（见下面「Agent 优先用 MCP」）。

## 什么时候用

- 画完原理图要生成固件引脚头文件（别再手抄引脚表）
- 原理图改版后要核对固件有没有跟上（改图没改代码是打板事故的头号来源）
- 出板前要抓多主控抢线（两个 MCU 同时驱动一条 I2C）
- 固件里的引脚宏写错了要修，又怕改坏风格

## 四步工作流

### 1. 采集快照（需要打开中的嘉立创EDA专业版 + easyeda CLI daemon）

```bash
python -m pincontract capture --project <工程名> --rules fixtures/pin-rules.json --header out/board_pins.h
```

内部走 `easyeda sch read` 读制造网表（与官方 sch check 同源，非几何猜测）。
没有 EDA 环境时跳过此步，直接用现成快照 JSON（格式照抄 sch read 返回）。

### 2. 生成 / 检测

```bash
python -m pincontract gen <快照>.json -o out/board_pins.h --markdown out/pins.md   # 退出码 0
python -m pincontract check <快照>.json --firmware <固件目录或文件>                  # 0=干净 1=输入错 2=有冲突
python -m pincontract check <快照>.json --firmware <固件> --define BOARD_REV=2      # 指定板卡版本分支
```

check 输出逐条冲突：代号 / 位置 / 原因 / 修复建议。**退出码 2 是有价值的失败**，
CI 里用 `|| true` 接住后读 --json 报告，别当崩溃处理。

**固件里有 `#if BOARD_REV == 1` 这类版本分支时必须给 `--define`**：不给的话工具
不知道哪支是活动分支，只能把两支都算"不确定"、报 `FIRMWARE_CONDITIONAL_DEFINE` warn，
真冲突会被这条 warn 盖住。MCP 侧对应参数是 `defines`。

规则缺口（`FIRMWARE_PIN_UNRESOLVED`）默认是 warn：那只脚没有任何规则能换算成固件
引脚号，工具不猜、也不自动修。要把它当失败拦在 CI 里，加 `--strict`。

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

## Agent 优先用 MCP

```bash
python -m pincontract mcp      # stdio，配到 DSH / Claude Code / Codex 的 MCP 配置里
```

| 工具 | 用途 | 关键参数 |
|------|------|---------|
| `pincontract_gen` | 出契约 / 头文件 | `snapshot` `format` `out` `prefix` `rules`；给 `out` 时成功响应带 `summary` `unresolved` `issues`，不给则直接返回头文件文本 |
| `pincontract_check` | 反查漂移 | `snapshot` `firmware` `prefix` `rules` `defines` `baseline` `strict` |
| `pincontract_contract` | 读契约结构化数据 | `snapshot` `rules` |
| `pincontract_diff` | 两份快照的改版清单 | `old` `new`；summary 含 `compReplaced` |
| `pincontract_impact` | 改版影响：这次改版要改几行 | `old` `new` + 可选 `firmware` `strict` `defines` |
| `pincontract_fix` | 安全修复 | `snapshot` `firmware` `apply` `backupDir`；默认 dry-run 只回补丁 |
| `pincontract_errors` | 诊断码百科 | 无 |

`defines` 收对象 `{"BOARD_REV": "2"}` 或数组 `["BOARD_REV=2"]`，与 CLI 的 `--define` 等价。
`pincontract_fix` 不带 `apply` 时只回 `patches` / `diff` / `remaining`，看完再带 `apply: true` 写回；
写回后响应里的 `summary.remainingErrorsAfter` 是当场复验的结果，别自己再猜。
七个工具都带 `outputSchema` 与 `structuredContent`，客户端直接读字段，不用解析文本。
契约有 error 时 `gen` 直接返回 `isError`，不写半成品文件；有 warn 或 unresolved 时照常
返回，但会把这些列在响应里——**别只看 `written` 就当全绿**。

## 配置与首次上手

```bash
pincontract init --firmware src     # 写出 .pincontract.json + pin-rules.json 副本
pincontract check snapshot.json     # 不用再带 --firmware/--prefix/--rules
```

配置从当前目录往上逐级找，相对路径按配置文件所在目录解析，**命令行永远压过配置**。
`selfcheck` / `evidence` 只能在仓库根跑（核对仓库内 fixtures 与 docs），在别处会明说位置不对。

## 硬边界

- 网表静音（netlistAvailable=false）时工具拒绝出结论——此时 net 全是 null，别绕过它手工编结论。
- 推导不出编号的脚在 unresolved 里留空，工具不猜；agent 也别替它猜。MCP 的 `contract`
  总会回 unresolved 明细，`gen` 在给了 `out` 时也会回——看到它非空就该去补 `fixtures/pin-rules.json`。
- 条件编译求不出的分支（`#if UNKNOWN`）是 warn 不是 error；能确定的版本分支要主动给
  `--define` / `defines`，别让"求不出"变成"看起来干净"。
- 快照 JSON 是唯一事实来源；改判据改 fixtures/pin-rules.json，不改生成物。
- 完整案例与异常证据见 docs/CASES.md；能力四要素见 docs/CAPABILITY.md。