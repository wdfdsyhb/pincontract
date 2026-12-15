# 工具能力说明（对应立项反馈：可复用的工具能力）

> 定位声明：**作品是 pincontract 工具本身**。仓库里的 ESP32-S3 呼吸灯板（真实 EDA 工程
> 与演示视频里的那块板）只是工具的真实验证对象，不替代工具。工具是零依赖 CLI，任何
> 嘉立创EDA专业版用户装上就能对自己的工程跑。

## 能力总览

十九个子命令加若干开关 = 多项可独立复用的能力，全部只依赖 Python 标准库：

| 能力 | 子命令 | 输入 | EDA 操作 | 输出 |
|------|--------|------|---------|------|
| 快照采集 | `capture` | 打开中的嘉立创EDA工程 | easyeda CLI `sch read` 读制造网表（与 sch check 同源，非几何猜） | 快照 JSON（器件/引脚/权威 net） |
| 契约生成 | `gen` | 快照 JSON + 引脚规则表 | 只读快照，不再触 EDA | C 头文件 / PlatformIO 片段 / STM32 HAL 宏 / Markdown 引脚表，全部带溯源 banner |
| 漂移检测 | `check` | 快照 JSON + 固件源码 | 同上 | 差异报告（JSON/Markdown/终端表），退出码 0/1/2 |
| 就地修复 | `fix` | 快照 JSON + 固件源码 | 同上 | 默认打印 diff（退出码 3 = 有待改）；`--apply` 才写回，按行改、保编码、保换行、保原宏写法 |
| 基线豁免 | `check/fix --baseline FILE`（`--write-baseline` 签收） | 快照 + 固件 + 基线文件 | 不触 EDA | 只剩新增冲突；压掉的条数与 error 数照打；基线里已修好的点名提示删 |
| 改版影响 | `impact` | 新旧两份快照 + 可选固件 | 不触 EDA | 图侧变更 × 受影响宏 × 应改成什么；新冲突与改版前老账分开；退出码只看新增 |
| 看板 | `gen/check/impact --html FILE` | 契约或差异报告 | 不触 EDA | 自包含单页：角色配色脚格子、悬空、未解析、本次变更 |
| 契约回读渲染 | `render` | `gen` 写出的 contract.json | 不触 EDA | 从契约 JSON 重新渲染任意格式（c / md / pio / hal / zephyr / arduino），换模板不用重抓快照 |
| 改版变更清单 | `diff` | 两份快照 | 不触 EDA | 这次改版动了哪根线、加了哪个器件（COMP_ADDED / COMP_REMOVED / PIN_NET_CHANGED） |
| LLM 解释 | `explain` | `check` 的差异报告 | 只读报告 | 指定厂商模型的逐条解释 Markdown（兼容性实测用） |
| 候选主控列举 | `gen/check/fix --list-controllers` | 快照 JSON | 只读快照 | 快照里被识别成主控的位号、脚数、型号（无主控时列出脚数 ≥20 的器件供判断） |
| 边改边查 | `check --watch` | 同 `check` | 不触 EDA | 保存即重跑：每轮打变了几个文件、新结果与退出码。轮询而不装 watchdog，全项目零依赖 |
| 补丁包 | `fix --patch FILE` / `--backup-dir DIR` | 同 `fix` | 不触 EDA | 标准 unified diff（行尾 \r 原样保留，CRLF 工程能直接 `git apply`）；`--backup-dir` 先备份再写，写完重读逐行对账 |
| 规则体检与草案 | `rules` / `rules --snapshot X --init -o draft.json` | 规则表 + 可选快照 | 不触 EDA | 正则能否编译、id 是否重复、必填字段、按需编号脚的覆盖率；草案按脚名前缀聚类生成，写新文件不动原表 |
| 生态导出 | `gen --zephyr FILE` / `gen --arduino FILE`（或 `render --format zephyr/arduino`） | 契约 JSON | 不触 EDA | Zephyr devicetree overlay（节点 + 别名）、Arduino `pins_arduino.h` 常量；解析不出脚名只写注释并说明，不猜 |
| Agent 接入 | `mcp`（stdio MCP server） | 快照 + 固件（+ 基线） | 不触 EDA | 九个工具：`pincontract_gen` / `check` / `contract` / `diff` / `impact` / `fix` / `plan` / `compat` / `errors`，全部带 `outputSchema` 与 `structuredContent`，客户端不用解析文本。`impact` 把改版影响搬进 Agent（不再 shell 出去），`fix` 默认 dry-run 只回补丁与剩余错误数。check 支持 `defines`（等价 CLI 的 `--define`，用来指定板卡版本分支）与 `baseline`；gen 指定 `out` 时成功响应同时回 `summary` / `unresolved` / `issues`，Agent 不必再自己解析头文件；不给 `out` 时直接返回头文件文本 |
| 一行 CI 门禁 | GitHub composite action `action.yml` | 任意仓库的快照 + 固件目录 | 不触 EDA | `uses: wdfdsyhb/pincontract@v0.31.0` 两行接入；有 error 即红；`rules`/`prefix`/`baseline`/`install-ref` 可选 |
| 提交钩子 | `.pre-commit-hooks.yaml`（`pincontract-check`） | 同 `check` | 不触 EDA | pre-commit `repo: https://github.com/wdfdsyhb/pincontract` 一段接入；提交前当场对账 |
| 看板 v2 | `--html`（增强） | 同看板 | 不触 EDA | 深色跟随系统（`prefers-color-scheme`）、打印样式、页内筛选框（脚名/网络/宏）、窄屏横滚桌面表头吸顶 |
| 契约兼容性 | `compat` | 两份 contract.json | 不触 EDA | SemVer 结论（BREAKING / ADDITIVE / PATCH）+ 宏级变更清单（删/改名/换脚/类型变/值变/新增）；`--fail-on` 可让 breaking 返回 2 |
| 引脚规划 | `plan` | 快照 + `--need` | 不触 EDA | 从 spare 脚里按需求分配（I2C/SPI/UART 按组算脚），每条写理由；排除清单分 reserved / in_use / power / ground 并给原因 |
| 电气规则检查 | `erc` | 快照 | 不触 EDA | ERC-lite 四类：LED 缺限流电阻 / I2C 缺上拉 / 按键无上下拉 / 电源脚与电源轨电压不符（error）；不依赖规则表家族 |

装成命令用：`pip install .` 之后直接 `pincontract gen snapshot.json`，规则表随包安装，
`capture` 也在包里，在仓库外任何目录都能跑（不再依赖当前工作目录）。
`selfcheck` / `evidence` 是例外——它们核对仓库内 `fixtures/` 与 `docs/`，只能在仓库根运行，
在别处会明说"位置不对"并列出仓库外该用的命令。

首次上手：`pincontract init --firmware src` 在当前目录写出 `.pincontract.json` 与
`pin-rules.json` 副本，之后 `check snapshot.json` 不用再带 `--firmware/--prefix/--rules`。
配置从当前目录往上逐级找，相对路径按配置文件所在目录解析，**命令行永远压过配置**。

## 验收方法（每个能力一条复现命令 + 预期结果）

见 [docs/CASES.md](docs/CASES.md)：二十六个案例（C1–C26，含两个真机导出工程、六组共十四类
真实固件方言、以及规则缺口 / 条件编译 / 多主控抢线等异常路径），全部附真实运行输出与退出码，
评审机器可直接复跑。`python -m pincontract selfcheck` 一条命令把全部案例跑一遍并逐条断言。

## 设计边界（垂直但可迁移，不扩功能）

- 推导不出编号的引脚**留空不猜**（unresolved 字段），绝不编造。
- 网表静音（`netlistAvailable=false`）时拒绝出结论：所有脚 net 都是 null 不能当设计。
- `fix` 默认 dry-run，防止误写固件；写回保留 `GPIO_NUM_n` / `"PA5"` 等原写法。
- 快照格式照抄官方 `sch read` 返回，任何能导出该格式的工程都能喂进来——垂直于
  引脚契约一件事，但换一块板、换一个工程就能复用。
- 脚名先归一化再匹配（`PA5_SPI1_SCK` / `PA6/ADC12_IN6` 这类带功能后缀的写法），
  但报告与头文件注释**只用原始脚名**，不会把归一化后的短名当证据写出去。
- `check` 的失败必须是响亮的：固件路径不存在、文件为空、二进制、一个引脚宏都没扫到，
  统统 `exit 1`；契约自身的 error（如 `NO_CONTROLLER`）也进报告与退出码。宁可红得烦人，
  不能绿得可疑——CI 里一次假绿，后面就没人再信这份报告。
- 写回固件只按行改：编码与 BOM 从原文件探测、换行逐行保留、目标行对不上就跳过并报出来。
  整文件重写会把 CRLF 变成 LF、把 GBK 注释变成乱码，一个工程几百行注释一起毁掉。