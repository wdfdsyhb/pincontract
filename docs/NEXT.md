# 当前状态（2026-12-16 更新，含 P0/P1 全部功能 + 展示与 CI 三件套 + selfcheck 一键验收 + 立项自证 + 页面数据驱动 + 展示层修复 + 审计修复必修 1-5 与建议修 6-13 + PCB 对账机械焊盘降级与 PCB 文档自动发现 + 固件侧设备树回流 + 真机现场再造 + 第二轮评审的误判与假绿修复 + 第十九轮证据链与数据完整性修复 + MCP 接入口 + 六组共十四类真实固件方言 + 第二十七轮安全修复 + 第二十八轮条件编译精度与 MCP 能力对齐 + 第二十九轮索引缓存/扫描收窄/MCP 七工具/打包与 init/条件编译常量求值 + 第三十轮载板排针侧契约 + 第三十一轮可信修复版：外部审计 18 条逐条落地、编译门禁、selfcheck 覆盖分档 + 第三十二轮外部复审六条：Zephyr 节点命名不丢网络、MCP 写回失败即 isError、反向网表不一致拒收、极性分 fact/rule/assumption 三级、排针进 MCP 生成与检查、文档计数由脚本守 + 第三十三轮公开工程语料两份（CyberTrack-A1 / maze-car）+ 第三十四轮复审修复：同网反向 LED 极性冲突不判 fact、Robot 快照因无显式许可证移除 + 第三十五轮契约兼容性 compat / 引脚规划 plan / ERC-lite erc + 第三十六轮复审七项：compat 补 PART/PIN_COUNT/LOCKED 宏面、plan --strict 与候选随分配推进、MCP 加 plan/compat、selfcheck V21–V23、ERC 模块降级，v0.30.0 + 第三十七轮工程化加固：CI 矩阵 8→5 与缓存、不变量测试、新模块覆盖率各自 ≥90%、nrf 家族规则修复、README 首屏重写、干净 venv 安装 job，v0.31.0 + 第三十八轮复审四项缺陷：AST 条件求值、SW 网络误判、成组规划、接口协议校验，v0.31.1）

## 第三十八轮：复审四项缺陷——条件求值硬化、SW 网络误判、成组规划与协议校验（v0.31.1）

v0.31.0 后的外部复审抓了四个真缺陷，另两条加固顺手一起收：

- **#if 求值改用 AST 白名单**：原实现把表达式文本交给 `eval`（空 builtins），`_EXPR_OK` 允许 `**` 与 `<<`，固件里一句 `#if 9**9**9` 能把扫描卡死 6 秒以上。现在表达式限长 1024、移位只允许 0–64，`eval` 换成 `_eval_ast` 白名单（整数常量 / 一元 / 四则 / 取模 / 位运算 / 逻辑短路 / 比较链），`**` 直接拒绝。`!` 前缀替换后带前导空格导致 `not` 表达式解析失败的问题也一并修掉。
- **整数除法按 C 向零截断**：原先把 ` / ` 机械替换成 `//`，`-3/2` 得到 -2 而 C 是 -1。新增 `_c_div` 与 C 符号取模；`-3/2 == -1`、`-3%2 == -1` 现判真，除零返回求不出。
- **ERC 按键网络不再误报 SW**：`_KEY_NAME_RE` 原先匹配裸 `SW`，只接电感的开关电源节点被报 `ERC_KEY_NO_PULL`。改成 `SW` 必须带 `_` 或数字（`SW1` / `SW_KEY`），且网络成员里带电感 / 二极管 / 磁珠 / 保险丝 / TVS 时按开关节点跳过；真机 3 页快照只剩 KEY、STOP_KEY，5 页快照只剩 I2C 上拉两条。
- **plan 成组需求整组分配**：I2C / SPI / UART 只剩 1 只脚时不再分半组。按 `groups = min(want, len(pool) // per)` 取整组，不足写进 notes「只凑得出 N 路（M 只），不拆半」；单脚需求保持原提示。
- **顺手加固**：`explain` 只接受 `http/https` 接口协议（file / ftp 早退）；`baseline` 的 sha1 标注 `usedforsecurity=False`。

新增回归 `tests/test_round34_review.py` 16 条。测试 996 → 1012；诊断码 69、子命令 19、MCP 工具 9 不变。

## 第三十七轮：工程化加固——CI 瘦身、不变量、覆盖率、README 首屏（v0.31.0）

功能自 v0.30.0 起冻结（复审建议：把时间留给提交材料），这一轮只做「别人信不信、改得快不快、评审第一眼看懂不懂」：

- **CI 矩阵 8 → 5**：ubuntu 3.10/3.11/3.12/3.13 + windows 3.12 一个；`setup-python` 开 pip 缓存（`cache-dependency-path: pyproject.toml`）；`--with-tests`、覆盖率、仓库产物一致性（`render_site --check` / `check_fresh` / `check_docs`）只在 ubuntu 3.12 主 job 跑，其余 job 跑 `pytest -q` + `demo.py` + 不带 `--with-tests` 的 selfcheck（写 `out/selfcheck.local.md`，不碰共享产物）+ `mcp --selftest`。
- **新模块覆盖率门禁**：`tools/check_coverage.py` 读 `out/cov.json`，要求 `compat.py` / `plan.py` / `erc.py` 各自 ≥ 90%，接进主 job；erc 补了 9 条分支测试（渲染/空报告/转义/电压解析/成员跳过/模块降级/按键下拉/地网络），87.6% → 96.3%。
- **不变量测试** `tests/test_invariants.py`（9 条）：11 个可生成夹具 gen→check 恒 0 差异且 assignable>0；fix 连续 apply 第二次 0 改动；compat(c,c) 恒 PATCH、case1↔case2 双向 BREAKING；plan 分配两两不重叠且确定性。
- **修 nrf52840 规则缺口**：`nrf-p` 的 family/appliesTo 从 `["nrf"]` 改为 `["nrf52","nrf53"]`（`_FAMILY_SPECIFIC` 会让宽家族 nrf 对 nRF52 让位，导致 case7 生成 0 可分配脚、check 扫到 0 个宏）。现在 case7 可分配脚 4、check rc 0。
- **README 首屏**：开头 20 行讲清「解决什么问题 / 三条命令 / 结果长这样（真实 check 输出）」，其余章节不动。
- **干净 venv 安装 job**：新 `install` job 在 `/tmp/pc-venv` 里 `pip install .` 后跑 `gen → check` 闭环并读 `--version`，证明零依赖装上就能跑。
- **文档数字**：996 条测试 / 69 个诊断码 / 19 个子命令 / 9 个 MCP 工具，由 `check_docs.py` 守住。

### 数字

测试 978 → 996（新增 test_invariants.py 9 条 + test_round33_features.py 的 ErcRenderAndEdgesTest 9 条）；诊断码 69 不变；子命令 19；MCP 工具 9。

## 第三十六轮：复审七项——宏面补全、严格规划、MCP 双工具、ERC 降噪（v0.30.0）

第三十五轮复审提了七项，全部落地：

- **compat 补全宏面**：`_macro_surface` 之前只走 `allocate_macro_names`（assignable + spare），漏了 `PART`、`PIN_COUNT` 与 `LOCKED_*`。新增 `allocate_all_macro_names`（与 `render_header` 同序），换主控型号 → PART/PIN_COUNT 值变也判 BREAKING；锁脚清掉 `firmwarePin` → `MACRO_REMOVED`。
- **plan --strict 与候选推进**：加 `--strict`，分配不足（shortage > 0）返回 2 并在 stderr 点明缺几只；`ranking.candidates` 改为每步分配前的剩余候选（前 8），不再每个需求都抄同一份初始 spare、也不再把已分配脚列进去。
- **MCP 加两个工具**：`pincontract_plan` / `pincontract_compat`，七个 → 九个；plan 的 strict 不足与 compat 的 failOn 命中时返回结构化 isError。
- **selfcheck 加三条**：V21 compat（case1→case2 出 BREAKING、`--fail-on breaking` rc 2、`--current-version 1.4.2` 给 2.0.0）、V22 plan（case1 `--need LED:2,I2C`）、V23 erc（case1 出两条 ERC_I2C_NO_PULLUP）；23 条案例，报告分档 22 当场验证 / 10 另有证据 / 2 人工。
- **ERC 模块降级**：名字/封装像模块或成品板（module|board|relay|breakout|shield|carrier、模块/继电器/开发板/核心板/底板/扩展板/子板）时电压不符由 error 降 warn，message 说明「额定电压只能从名字猜」；SENSOR 等普通器件仍 error。ERC.md 补四条「避免假阳性」，包括 I2C 上拉只看板上电阻、模块内置上拉会误报。
- **文档口径可检查**：`tools/check_docs.py` 新增子命令数与 MCP 工具数两项检查（19 子命令 / 9 工具），README 的 MCP 段补全九个工具（此前写五个），CAPABILITY 改「十九个子命令」「二十六个案例」。

### 数字

测试 960 → 978（tests/test_round33_features.py 17 → 35 条）；诊断码 69 不变；子命令 19；MCP 工具 9。

## 第三十五轮：契约兼容性 / 引脚规划 / ERC-lite（v0.29.0）

前四轮修的是「已有能力把话说准」。这一轮加三样用户真要用的东西，都只读快照/契约，不联网、不触 EDA。

### compat：两份契约比出 SemVer 结论

固件要跟板子走，板子改一次版，固件侧宏面变了多少要有账。`compat old.json new.json` 按宏名、脚位、网络、值、
类型逐项比，给 BREAKING / ADDITIVE / PATCH 三档与建议递增（major/minor/patch）：
删宏、改名、换脚、值类型变（数字 ↔ 字符串）= BREAKING；只新增 = ADDITIVE；一致 = PATCH。
`--fail-on` 默认 breaking（命中返回 2），可调 additive / any；`--current-version` 直接写出下一个版本号。
实测 case1→case2 抓出 MACRO_REBOUND（LED_CTRL 从 U1.4 换到 U1.7）+ MACRO_RENAMED + MACRO_ADDED 三条，exit 2。

### plan：从 spare 脚里按需求挑脚，每条写理由

`plan snapshot --need "LED:2,I2C"`：只从 spare 脚里挑（保留脚、已接信号、电源地进排除清单并写原因），
I2C/SPI/UART 按组算脚（I2C 一路 2 脚、SPI 4 脚、UART 2 脚），带 ADC/触摸等特殊功能的脚排后面。
case1 上 LED×2 + I2C 分配 4/4 只（IO6/IO7/IO10/IO11），排除 14 只分 reserved / in_use / power / ground 四类。

### erc：不依赖规则表家族的 ERC-lite

`erc snapshot` 直接从网表判四类：LED 缺限流电阻、I2C 缺上拉、按键无上下拉、器件电源脚电压与电源轨不符
（最后一条是 error，其余 warn）。前三条按网表成员与拓扑判，与规则表无关，换芯片也能查。
有 error 返回 2。

### 数字

诊断码 65 → 69（新增四条 ERC_*，阶段表加第 7 阶段「电气规则」）；测试 943 → 960（新增
tests/test_round33_features.py 17 条）；子命令十四个 → 十七个。新增 docs/ERC.md 与 docs/RULES.md。
README 新增「十三点五」章节与目录行，CAPABILITY 能力表追加三行，CASES 加 C26 整节。

## 第三十四轮：同网反向 LED 不判 fact，无许可证语料撤出（v0.28.2）

外部复审挑出两个问题。**一是极性拓扑推断只取先遇到的那只 LED。** 同一根网络上并了接法相反的两只
LED（D1 阳极接主控、阴极接 GND 推高有效；D2 阴极接主控、阳极接 3V3 推低有效），`_led_polarity` 遇到
第一个候选就 return，把 HIGH 标成了 fact。现在整条链路收集候选：只有唯一一致才 fact；同时出现高
低两种就留空、新增 `POLARITY_CONFLICT` warn，固件侧按 assumption 输出并在 overlay 注释里点名。
同向并联的两只 LED 仍判 fact。**二是 Robot 快照授权。** UnCrash-ORG/esp32_s3_central_control 无
LICENSE、README 也无许可声明，快照与对应测试已从公开仓库移除，只限本机验证。上一轮「两份」的
数量口径同步改成两份（CyberTrack-A1 + maze-car）。诊断码 64 → 65。

## 第三十三轮：从 GitHub 公开仓库抓两块真板进语料库（2026-12-15）

本机真工程只有三份，语料库要扩。这一轮从 GitHub 公开仓库找到带 .eprj3 工程的板子，用同一套
`capture --all-pages --with-pcb` 抓了两份回来：

- **CyberTrack-A1**（miclle/cybertrack，Apache-2.0，6 页）：119 器件 / 79 网络 / U1 ESP32-S3-WROOM-1-N16R8，
  gen 主控 23 可分配 / 30 信号 / 0 错误 / 5 警告 / 1 未解析；PCB 对账 0 冲突；生成的头文件回读 34 个宏 0 差异。
- **Robot**（UnCrash-ORG/esp32_s3_central_control，2 页）：80 器件 / 63 网络 / U2 ESP32-S3-WROOM-1U-N4，
  gen 27 可分配 / 36 信号 / 0 错误 / 6 警告 / 2 未解析。**它的 PCB 比原理图旧**：compare_pcb 如实报
  10 条网络板上缺 + 5 条成员不一致，测试把这个数字锁死，不藏起来。（第三十四轮复核该仓库无显式许可证，快照与测试已移除。）

- **maze-car**（NewbieXvwu/maze-car，MIT，1 页）：12 器件 / 27 网络 / U1 EA_AGENT__ESP32_S3_MOD，
  19 可分配 / 19 信号 / 0 错误 / 0 警告 / 0 未解析。这块板由仓库 layout.py 生成，PCB 焊盘上没有网络（板未导入网表），
  快照如实写 pcb.available=false 与原因，不假装对账。

边界一例：`Enter-tainer/gps_tracker`（Apache-2.0，5 页）抓取时工具拒绝合并——位号 C2 在不同图页对应
两个 primitiveId，按设计不静默二选一。这是对的，不为了凑语料去绕。

快照落在 `demo/corpus/`，回归测试 `tests/test_real_corpus.py` 10 条；语料两份公开 + 一份本机 GPL 验证。
文档里所有测试数同步到 943（+4 skipped）。

## 第三十二轮：复审再挑六条，一条都不留在「已知问题」里（v0.28.0）

上一轮说「全部清零」说得早了。新一轮外部复审确认了 3 个代码问题、3 个工程/文档问题，
还顺手点出两个不该隐瞒的边界。这一轮把它们逐条落地成代码和测试。

### 六条都修在哪

**1. Zephyr 节点名碰撞会丢网络。** 网络名规范化后 `LED-A` 和 `LED_A` 都成了 `led_a`，
生成器把第二根当成「同一网络出现在多个脚上」直接跳过，注释还写错原因。
现在节点名走与 C 头文件同一套命名空间（撞名得 `_2` 稳定后缀），只有**网络原名真的相同**
才按多脚处理。实测两根网络都拿到节点：`led_a` 与 `led_a_2`。

**2. MCP 写回失败仍报成功。** `pincontract_fix` 传 `apply=true` 时，只读文件导致
`applied=0`、有 skipped、写后仍剩 error，顶层仍是 `isError=false`，AI 会以为成功了。
现在返回里 `applied` 表示「实际是否全部写入成功」，出现「计划有补丁但写入为 0 / 有跳过或
不匹配 / 写后校验仍有 error」任一情况就 `isError=true`，并附 `applyErrors` 说明哪一条没落地。

**3. 反向网表不一致被静默吞掉。** 脚上没有网络，`nets[]` 却把它列在某个网络名下：
以前只记一条 dropped 就不管了，脚被当成普通空闲脚。现在与正向不一致同等对待，
按 `NET_PIN_DESYNC` 拒绝继续并给出「哪只脚、在哪个网络名下」。

**4. `verify_compile.py --pio` 在本机跑不通。** 三个根因分开修：ESP-IDF 入口必须是
`void app_main(void)`；日志只留末尾 2000 字符会把根因截掉，改成头尾各留一段；
本机 `~/.platformio` 是指向 D 盘的 junction，PlatformIO 用 C 盘路径串加载平台、包却在 D 盘，
`os.path.relpath` 跨盘抛 `ValueError`——现在临时工程建在与包同盘的目录，并把
`PLATFORMIO_CORE_DIR` 设成解析后的真实路径。修完 `--pio` 三层 3/3 通过。
同时把 Zephyr 验证层的边界写进注释与文档：只做符号级 C 语法门禁，不跑 west build、
不校验 DTS 语法与 binding。

**5. MCP 的排针闭环。** 上一轮 `pincontract_contract` 能查排针契约，但 `pincontract_gen`
不能生成排针头文件/Markdown、`pincontract_check` 只走 MCU。现在两个工具都加
`mode=auto|mcu|header`（gen 另加 `ports`）：header 模式调 `build_header_contract`，
生成 C 头文件或 Markdown；检查模式把排针问题映射成 conflicts、不需要 firmware 参数。
`auto` 在没有主控且有排针时自动走排针。生成—检查在 MCP 侧也能闭合。

**6. 文档漂移。** 测试数、诊断码数、能力口径又对不上了。新增 `tools/check_docs.py`：
实跑收集单元测试数与诊断码数，对照 README/CASES/SUBMIT/WORK-SUBMIT/DESIGN/CAPABILITY 里
写的数字；再扫三条已过时的说法（旧 `is_mcu` 门槛、旧 DTS 属性边界）。
CI 的 test job 在 `check_fresh` 后接一个 `check_docs` 步骤，从此数字靠脚本守。

### 规则表开始说清自己从哪来

每条家族规则、保留脚、方向线索、极性线索都补了 `source` / `version` / `appliesTo` /
`exceptions`。`rules check` 见缺元数据记 warn，`exceptions` 形状不对记 error。
家族规则全部带上适用家族，`firmware_pin` 也按家族过滤——之前 STC89C52RC 的 `P1.0`
会被 MSP430 的规则配走，现在新增 8051 家族规则，由它自己接。
主控不在任何家族里时新报 `FAMILY_UNCOVERED` warn（不影响退出码），引脚名一律不从规则表猜。
诊断码 63 → 64。

### 极性分三级，不再只有「规则」和「猜」

- **fact**：从拓扑读出来的。主控脚经限流电阻到 LED 阳极、阴极接地 → 高有效；
  阴极经电阻到主控脚、阳极接正轨 → 低有效。
- **rule**：规则表 polarityHints 命中（如 NRST/RESET → 低）。
- **assumption**：都没有，按网络名习惯猜，Zephyr overlay 里单独写注释提醒改这一处。

`polarity_basis` 落到契约 JSON（`polarityBasis`），不再把「规则命中」和「按网络名猜」
混在一起写。未知极性仍然会默认生成 `GPIO_ACTIVE_HIGH`——这点如实说，它只是 assumption。

### 数字

| 项 | 值 |
|---|---|
| 测试 | 943 条（+4 skipped） |
| 新测试 | `tests/test_round32_review.py` 20 条（碰撞、写回语义、反向网表、排针 MCP、极性 fact、家族覆盖、元数据、编译门禁助手） |
| 诊断码 | 65（63 → 65，新增 FAMILY_UNCOVERED / POLARITY_CONFLICT） |
| 规则表 | familyRules 10 条，四组规则全部带 source/version/appliesTo/exceptions |
| 编译门禁 | --pio 本机实测 3/3 通过（header/zephyr/pio）；Zephyr 层是符号级 C 语法门禁，不是 west build |
| 版本 | 0.28.2（包、action.yml、README badge、CAPABILITY） |
| 公开工程语料 | +2 份：CyberTrack-A1（6 页 119 器件 79 网络，0 PCB 冲突）、maze-car（1 页 12 器件 27 网络，PCB 未导入网表如实记录）；Robot 因无显式许可证已移除；gps_tracker 因跨页重复位号 C2 被工具拒绝 |

## 第三十一轮：别人替我挑毛病，我把它变成回归用例（v0.27.0）

一份外部审计列了 18 条问题，从「跨文件同名宏互相覆盖导致假绿」到「文档里的测试数对不上」。
这一轮没有加新功能，全部用在把「不漏检、不误改、生成物真的能编译」这三件事坐实。

### 一、最值钱的三条：它们都能让工具一边错一边报绿

**跨文件同名宏。** 扫描器原来按宏名全局去重，后出现的同名宏会把先出现的删掉。实测：
`a.h` 写 `BOARD_U1_LED_CTRL 999`、`z.h` 写 `4`，最后只剩 `z.h`，`check` 返回空冲突。
**错的那份定义凭空消失，对错还取决于 `os.walk` 的遍历顺序。** 现在按 `(宏, 文件)` 去重，两份都留着，
另报 `DUPLICATE_MACRO_ACROSS_FILES`——哪个生效取决于 include 顺序，工具看不见，就不该替人决定。

**过期补丁。** `fix` 只判「这行是不是该宏的定义行」，不比对内容。补丁生成后人工把值改成 6，
旧补丁照样把 6 覆盖成 7。现在逐字比对 `old_text`，不匹配就跳过并报「现在是什么、补丁基于什么」。
写盘也从 `write_bytes` 原地截断改成同目录临时文件 + `fsync` + `os.replace`。

**STM32 系列猜错。** 系列正则只有 `[FHGLW]`，三字母系列全漏且默认回落 F1。
`STM32U575` 生成 `#include "stm32f1xx_hal.h"`——能编译过，错在库里，这种错最难发现。
现在补全 U5/WB/WL/C0/H5/MP，认不出时写 `stm32xx_hal.h` 并提示用 `--hal-include`，不再猜。

### 二、编译门禁：先证明它能抓住错误，再说它能通过

`tools/verify_compile.py` 三层：C 头文件真编译（`-Wall -Wextra -Werror`，数字脚用
`_Static_assert` 断言值、字符串脚用 `sizeof` 断言确实是字符串）、Zephyr overlay 语法检查、
PlatformIO 真跑（`--pio` 显式开关，不进 CI 因为要联网装平台包）。

**第一版是假绿。** 用 `cc -E` 预处理整个 overlay，删掉 `#include <zephyr/dt-bindings/gpio/gpio.h>`
后照样通过——预处理不做名字解析，未声明的标识符原样留在输出里。
改成 `-fsyntax-only` 并只编译「overlay 自己的 include + 它用到的符号」之后，反向验证才成立：
删 include 必红、恢复必绿。同样反向验证过 PlatformIO 的引号（裸 `"PA5"` 被 ini 吃掉，
编译报 `'PA5' undeclared`）。

一条门禁没做过反向验证，就不知道它挡不挡得住东西。

### 三、selfcheck 从「13/13 通过」变成「34 条各归各的档」

以前报告写「13/13 通过」，README 的验收表有 34 行，读者自然以为 34 条都验过了。
现在案例扩到 20 条（补基线签收与到期复活、impact、fix --patch、history、errors、
demo.py、设备树引脚对账），报告附一张 34 条目标的分档表：**21 条当场跑过、
11 条另有证据（单测/CI/仓库文件，写明指向哪）、2 条人工验收（真机连板、耗时基准）**。

把「有别的证据」和「selfcheck 跑过」分开算，是这份工具该有的自觉。

### 四、码表补了 10 个一直在抛、却查不到的码

`diff` 输出的 `PIN_REMOVED`、`COMP_REPLACED` 这些，还有摄取阶段新加的 `NET_PIN_DESYNC`，
一直在往 stdout 打，`errors --code` 却查不到——用户拿着报错原文去查百科，查到的是「无此码」。
现在补进表里，单开一阶段「改版对比」（7 条），另加 3 条归类到原有阶段。53 → 63。
配两条回归测试：一条扫源码里所有静态写死的码对表，一条钉住改版对比那 7 条。

### 五、数字

| 项 | 值 |
|---|---|
| 测试 | 905 passed / 4 skipped / 257 subtests（+68） |
| 新测试 | `tests/test_audit_regressions.py` 37 条、`tests/test_compile_gate.py` 13 条、错误码表漂移回归 2 条 |
| 诊断码 | 63（53 → 63，新增「改版对比」阶段 7 条 + 摄取/契约/固件各 1 条） |
| selfcheck | 20 条案例；34 条目标分档 21/11/2 |
| 编译门禁 | 6 项（3 案例 × header/zephyr），CI 新 compile job |
| 覆盖率 | 87%（6218 语句漏 783） |
| 版本 | 0.27.0（包、action.yml、README badge、CAPABILITY） |

## 第三十轮：板上没有主控时，契约该给谁（v0.26.0）

第二十九轮把工具做成了能装能跑的东西。这一轮补的是一块一直空着的形态：**板上根本没有 MCU 的板**。

扩展板、传感器载板、屏幕转接板，这类东西在 EDA 里画得比主板还多。它们的 `gen` 结果一直是
`NO_CONTROLLER` 加零产出——这个行为本身是对的（不能编造主控），但用户的活还没干完。他们的
真实交付物是**排针接线契约**：哪只排针脚走哪根网络、这根网络归外部主控驱动还是板内自足、
板内又挂着什么负载。

### 一、新子命令 `header`：从「没主控」到「接线表」

```bash
python -m pincontract header snapshot.json -o board_header.h --markdown 排针接线表.md --json header.json
```

三样产物，三种读者：头文件给外部主控侧的固件（按名字接线），Markdown 表给焊接和写说明书的人，
JSON 给自动化和评审。

真机跑出来（三页 ESP32-S3 扩展板，46 器件 32 网络）：

```
排针 10｜脚位 80｜对外信号 22｜可达 22｜板内自足 2｜错误 0｜警告 0
```

### 二、三个刻意的选择

**宏值是字符串。** `#define BOARD_U1_PIN04 "LIGHT_AO"`，不是 `4`。排针脚号和主控 GPIO 编号
没有任何关系，写成数字一定会被人当引脚号用。测试里有一条断言：所有 `BOARD_<PORT>_PIN` 宏的值
必须以双引号开头。

**排针靠封装识别。** 那块板的 U1/U2 是 `HDR-TH_22P-P2.54-V-F` 的 2×22 排针，位号是 U 不是 J。
只按位号前缀判会把 44 个脚位漏掉一半。判据换成「非器件类型 + 有脚 + 封装特征 + 脚名全数字」，
位号前缀降为补充证据；同时 `TF-SMD`/`MICRO-SD` 卡座封装先排除——卡座是板载外设接口，不是对外排针。

**板内自足按全板判。** `--port U1` 时 J2/J3/J4 仍然是排针，不能因为它们没被选中就变成「板内负载」；
`DS_DQ` 挂在 U1.8 与 J6.3 上，只选 U1 时它仍然是对外信号（经 J6 出去）。这条口径是这一轮
自己踩出来的：第一版 `--port U1` 的接线表里，I2S 那几根网络的「板内负载」列凭空出现了 J2/J3。

### 三、修掉一处分类错误

`_RAIL_RE` 原来只认 `5V` / `3V3`，真实板上 `5V_IN` 和 `BAT` 被当成信号网络——
`5V_IN` 出现在对外信号表里，`BAT` 判 signal 还挂在 U3/U8 上。补成允许下划线后缀的电压段
再加一条 `BAT` 之后，两者正确归为电源轨。

### 四、数字

| 项 | 值 |
|---|---|
| 诊断码 | 53（新增 `HEADER_NOT_FOUND` error / `HEADER_NO_SIGNAL` warn） |
| 测试 | 837 passed / 4 skipped / 257 subtests |
| 新模块 | `pincontract/header.py`（排针契约）、`pincontract/emit/header_c.py`（两种产物） |
| 新测试 | `tests/test_round26_header.py` 21 条 |
| 覆盖率 | 87%（5900 语句漏 755；header.py 92%、emit/header_c.py 93%） |
| 真机样本 | 三页扩展板（46 器件 32 网络）+ 五页集成板（36 器件 36 网络） |

## 第二十九轮：把「能用」变成「能装、能快、能接」（v0.25.0）

这一轮没有加新的方言，也没有加新的诊断码。做的是三件让工具真正能被别人用起来的事：
把重复计算摊平、把扫描范围收窄、把入口从「仓库根跑脚本」变成「pip 装完就能跑」。

### 一、索引与缓存：把 O(n) 摊平成 O(1)

`component()` / `net()` 原来是线性扫，`build_contract` 与 `_build_signals` 会反复调用；
`_macro_target_ex` 每调一次都要重建网络列表、位号列表，并对每个位号做一次 `re.sub`。
改成：

- `Component._pin_index()` / `Snapshot._index()`：按「列表长度」判失效，缓存放 `__dict__`，
  不进 `__eq__` / `asdict` / 序列化。
- `_NetIndex`：一次归一化建「全名 → 原名」与「首段 → 候选」两张表，简写匹配走桶。
- `_MacroResolver`：按宏名缓存 `(网络, 位号, 是否推测)`，同一宏在重复检测、
  covered_nets、逐宏比对里只算一次。
- `RuleSet.__post_init__`：把 `pinName` / `pattern` / `netPattern` 预编译成 `re.Pattern`，
  保留脚再按「器件 blob」缓存适用规则集。

10k 信号基准（2501 器件）：gen 2.593s / check 2.380s，改造前后同量级；
中小规模（500 / 2000 信号）check 稳定在 0.21s / 0.30s。

### 二、扫描默认剪掉构建产物

第三方库里的 `#define` 是误报大户，事后过滤不可靠——`build/` 里的旧头文件会真的被扫进来。
`scan_firmware` 现在默认剪掉 `.git .hg .svn .pio .venv venv __pycache__ build dist
node_modules managed_components out third_party thirdparty`，`check` / `fix` / `impact`
都支持 `--exclude DIR` 追加。只收目录名：传 `a/b` 直接退 2（用法错误要和「跑完有差异」区分，
否则 CI 会把敲错参数当成检查发现问题）。

### 三、MCP 补到七个工具，全部带结构化输出

`pincontract_impact`（改版影响）与 `pincontract_fix`（默认 dry-run，`apply=true` 才写回）
补齐之后，Agent 不用再 shell 出去。七个工具的 `tools/list` 都声明 `outputSchema`，
返回里同时带 `structuredContent`；`gen` 不给 `out` 时也回 `summary` / `unresolved` / `issues`。

### 四、pip 装完就能跑：capture 进包 + `pincontract init`

`capture.py` 从仓库根移进 `pincontract/capture.py`，`pincontract capture` 与 CLI 同一份参数表
（转发式，不重写一遍 argparse——两份迟早会漂）。`pincontract init` 一条命令铺好
`.pincontract.json` 与规则表副本，并打印三步下一步。

`config.py` 零依赖 JSON（TOML 只在 3.11+ 可用）：

- 相对路径按**配置文件所在目录**解析，不是 cwd——在子目录里跑 `check ../x.json` 也能找到规则表。
- 命令行给了的字段压过配置；`exclude` / `define` 这类列表是整体替换，不叠加。
- `selfcheck` / `evidence` 依赖仓库内 `fixtures/`，仓库外运行时明确说「只能在仓库根运行」并给出替代命令。

### 五、条件编译：两处静默选错分支

补真实写法语料时撞出来的，都属于「不报错，只是安静地选了错的那支」：

```
#if HW_REV >= 3
#define LED 4
#elif HW_REV == 2
#define LED 5
#else
#define LED 9
#endif
```

- **命中第一支后 `#else` 还生效**。原来只判「这一层当前是不是 on」，没有「已经有一支命中过」
  的记忆，于是同一宏被两条分支各定义一次，报出来是 `FIRMWARE_PIN_DUPLICATE` 加
  `PIN_NUMBER_MISMATCH`——看着像板上真接错了线。现在每层多记一个 `taken`。
- **`#if 0x0200 > 0x0100` 求不出**。`0x0200` 被标识符正则当成 `x0200`，`1U` / `0x0200UL`
  的后缀让 `eval` 直接抛。现在先把整数常量（十六/二/八/十进制 + `uUlL` 后缀）归成十进制。
  顺带把 `/` 换成 `//`：C 的 `7/2` 是 3，Python 的是 3.5。

新 fixture `fixtures/firmware/esp32s3-condchain` 把五种写法混在一份文件里：
`#if defined(HW_REV) && HW_REV >= 3` 起头的三支 `#elif` 加 `#else`、两层嵌套、
`#ifndef` 给的构建系统默认值、条件块里先 `#undef` 再重定义。默认值下对 case1 零差异，
`--define HW_REV=1` / `=2` 各退 2。见 `docs/CASES.md` C23。

### 六、测试与覆盖率

`tests/test_round28_perf.py`（35 条）钉住索引与线性扫结果一致、缓存命中返回同一对象、
坏正则仍在 `load` 时抛、排除目录生效、CLI 拒收路径式 exclude、七个工具都有 outputSchema；
`tests/test_round29_packaging.py`（15 条）钉住 capture 子命令、配置合并语义、init 幂等、仓库外提示；
`tests/test_round30_capture_cli.py`（37 条）钉住 capture 的失败路径——缺页拒绝写出不完整快照、
PCB 抓失败不毁原理图部分、网表静音无产物退 1；
`tests/test_round31_conds.py`（21 条）钉住 `#elif` 链与常量求值。

覆盖率 5545 语句漏 711 = **87%**（门禁 85%，capture.py 66% → 90%）。
816 passed / 4 skipped / 257 subtests；ruff E9,F 通过；selfcheck 13/13；evidence 14/14。

### 这一轮的判断

性能优化优先做索引与缓存，不先扩方言——方言已经六组十四类，再加一种的边际收益远低于
「同一份输入跑得更快、误报更少」。打包与 init 也是同一个理由：评委最可能做的是
`pip install` 之后跑 `gen` / `check`，这条链路不顺，前面所有功能都白做。
## 第二十八轮：太保守也是假绿（v0.24.0）

上一轮修 `#undef` 时，把"求不出来"和"确定不编译"当成了一件事。
后果比上一轮的 bug 更隐蔽：真 error 被降成 warn，退出码从 2 变 0，CI 直接放行。

### 一、确定不编译的分支里 #undef 是 no-op

```c
#define BOARD_U1_LED_CTRL 4
#if 0
#undef BOARD_U1_LED_CTRL
#endif
```

这段代码里 LED_CTRL 一定等于 4，原理图要的是 7，应该报 `PIN_NUMBER_MISMATCH` error、退 2。
上一轮之后它报 `FIRMWARE_CONDITIONAL_DEFINE` warn、退 0——因为 `#undef` 不管在不在活分支里
都把宏标成了 conditional。

**改法**：`elif name:` → `elif name and _maybe():`。`_maybe()` 判的是"这条路径有没有可能编译"，
它对外层已经 off 的嵌套块也返回 False——`#if 0` 里的 `#if UNKNOWN` 整块都不编译，
里面写什么都无所谓。四种情况现在都正确：

| 写法 | 是否编译 | 宏是否 conditional |
|------|---------|-------------------|
| `#if 0` 里的 `#undef` | 一定不 | 否（no-op） |
| `#if 1` 的 `#else` 里的 `#undef` | 一定不 | 否 |
| `#if 0` 包着 `#if UNKNOWN` 里的 `#undef` | 一定不 | 否 |
| `#if UNKNOWN` 里的 `#undef` | 可能 | 是 |

测试不只断言"宏还在、值还是 7"，还断言 `conditional is False`、`severity == "error"`、
CLI 退出码 `== 2`。上一轮的测试只断言了前两条，所以没抓到这条降级。

### 二、MCP 与 CLI 的能力差

Agent 走 MCP 时有两个坑，都是"看着成功"：

1. `pincontract_check` 没有 `defines`。CLI 能 `--define BOARD_REV=2` 求值版本分支，MCP 不能，
   于是 Agent 检查板卡版本固件永远只拿到"条件定义、无法判定"。现在 schema 加了
   `defines`（对象或 `["KEY=VAL"]` 数组，非法宏名直接 `isError`）与 `baseline`。
2. `pincontract_gen` 成功时只回 `written` / `bytes` / `controllers`。有 warn、有 unresolved
   也看不出来，Agent 以为全绿。现在成功响应同时带 `summary` / `unresolved` / `issues`，
   与 `pincontract_contract` 字段一致。

顺手补了 `pincontract_diff` 的 `summary.compReplaced`（原来只有 added / removed，
Agent 想知道"换了几颗料"得自己数 changes）。

### 三、文档与仓库卫生

- `docs/CAPABILITY.md` 停在 v0.10.1 时代：写"十二个子命令"（现在十三个，含 `mcp`）、
  表格没有 MCP 行、Action 示例还写 `@v0.10.1`、案例写"C1–C10"（现在 C1–C22）。
- `skills/pincontract/SKILL.md` 没提 MCP 也没提 `--define`，而 MCP 已经是 Agent 的主路径。
  补了「Agent 优先用 MCP」小节与五个工具的入参表，并把 `--define` 写进工作流。
- `action.yml` 的 `rules` 描述还是四类家族（espressif / stm32 / nrf / rp2040），
  内置表已覆盖九类（含 MSP430 / PIC / AVR / 瑞萨 RA）。
- 根目录 `_nomain.json`（一份没有 nets 的半成品快照）与 `_probe.py`（一次性拷贝脚本）
  已删——它们被跟踪着，评审点进去会以为是没做完的东西。

### 四、`FIRMWARE_PIN_UNRESOLVED` 的口径

评审问这个码该 warn 还是 error。结论是留 warn，理由写进 README：它说的是"我没有规则
换算这只脚"，不是"固件写错了"。老工程接入一次冒出十几只脚很正常，默认拦会把人挡在门外。
代价是规则缺口本身不让 CI 变红，所以 README 明写两条出路：`--strict`（warn 也算失败），
或先跑 `rules --snapshot` 看覆盖率、把缺的规则补进规则表——补完之后这只脚会变成真正的
`PIN_NUMBER_MISMATCH` error。

### 五、旁白那句"五百多条"

评审提到当前七百多条，旁白说"五百多"不算错但不如写实数。**决定不改**：成片重录要 50 秒
渲染加一次上传，而"五百多条"这种不绑死数字的说法本来就是为了避免每轮发版都要重录。

### 数字

| 项 | v0.23.0 | v0.24.0 |
|---|---|---|
| 单元测试 | 695 | 708 |
| 覆盖率 | 87%（4763 语句漏 633） | 87%（4807 语句漏 639） |
| 诊断码 | 51 | 51（口径不变，`FIRMWARE_PIN_UNRESOLVED` 仍为 warn） |
| MCP 工具 | 5 个，check 无 defines | 5 个，check 有 defines/baseline，gen 带 unresolved |
| 被跟踪的临时文件 | 2 个（_nomain.json / _probe.py） | 0 |

## 第二十七轮：会把对的代码改坏，比报错更糟（v0.23.0）

这一轮评审报的六类问题里，前两条不是「算错了」，是「算错了还动手改」。
`fix` 的承诺是「答案唯一才动手」，规则缺口下这个承诺原来不成立。

### 一、规则缺口拿物理脚号兜底（最危险）

```c
#define BOARD_U1_LED BSP_IO_PORT_10_PIN_04
```

瑞萨 RA 的这只脚归一成 `P1004`。规则表原来只收两位端口，`P1004` 匹配不上，`firmwarePin` 为空。
`_expected_value` 于是退回物理脚号，报「应写 1」，`fix --apply` 把正确代码改成两行：
原来那行留着，下面多出一行 `#define BOARD_U1_LED 1`。改完复验还报错，代码已经废了。

这不是瑞萨专属——任何「契约脚没有 firmwarePin」的规则缺口都这样。

**改法**：`_expected_value` 在 `firmwarePin` 为空时返回 `None`，绝不退回脚号；
`check` 出 `FIRMWARE_PIN_UNRESOLVED`（warn，`expected=None`，fix 指向补规则），`fix` 自动跳过。
同时把瑞萨规则补成覆盖一位或两位端口（P004 / P100 / P1004 / P1515 全过），
`roles._GPIO_NAME_RE` 认 `P` 加三到四位数字，新增 `fixtures/case11-renesas-ra6m-port10.json`
（端口 10 与 15 各挂一只脚）。

### 二、泛名宏的前缀简写也在自动改

工程里只有一条 `LED_CTRL` 网络时，`#define LED 1` 会被前缀简写映射过去，
报 `PIN_NUMBER_MISMATCH` 并自动改成 `#define LED 7`。`LED` 在简单固件里常是「开关状态」，
这次改写是错的。

**改法**：`_match_net` 加 `shorthand` 开关，新增 `_macro_target_ex` 返回 `guessed`；
简写命中的冲突仍然报 error（真漂移不能变绿），但 `expected=None`、`fix.plan` 不给 patch。
精确宏名（`BOARD_U1_LED_CTRL`）照旧给 patch。

### 三、条件编译三处求值漏洞

| 写法 | 原来 | 现在 |
|---|---|---|
| `#undef` 在 `#if 0` 里 | 照样删掉宏，宏无声消失 | 只在确定生效分支删；maybe 分支把宏标 conditional |
| 未知分支里的 `#define FEATURE` | 写进 `known`，`#ifdef FEATURE` 被当确定成立 | 只记「可能定义」，引用时返回 `None` |
| `#define FEATURE`（空值） | 定义正则要求有值，整条丢弃 | 单独识别，确定生效时记入 `known`（值空），不当引脚 |

另外 `_eval_cond` 里未定义的标识符原来按 C 语义判「确定假」，导致 `#if BOARD_REV == 1`
把 rev1 分支当不存在（假红）。改成返回 `None`——`BOARD_REV` 由构建系统 `-D` 传入，源码里看不见。

### 四、配置后缀宏被当引脚

`LED_ON` / `LED_MASK` / `LED_ACTIVE_LOW` / `BUTTON_DEBOUNCE` 原来四个都进 pins，
前三个报 `PIN_NOT_IN_SCHEMATIC`、`BUTTON_DEBOUNCE=20` 撞 USB_D+ 报保留脚误用。
默认 CI 不红，`--strict` 会红，报告也被噪声淹。

`_SKIP_NAME_RE` 补语义后缀（ON/OFF/LOW/HIGH/MASK/BIT/SHIFT/POS/STATE/MODE/POLARITY/
ACTIVE/DEBOUNCE/TIME/COLOR/COLOUR/BRIGHTNESS/DUTY），跳过时留 note（静默吞掉同样是假绿）。

### 五、MCP 工具层的「看着成功」

| 问题 | 改法 |
|---|---|
| `pincontract_gen` 契约有 error 仍 `isError:false` | 有 error issue 就 `ToolError`，附 issue 摘要 |
| `prefix` 直接透传，`my-` 也能生成非法宏名 | 复用 `cli._valid_prefix`，非法转 ToolError |
| banner 永远写 `fixtures/pin-rules.json (-)` | 传 `rules_sha` / `rules_path`，与 CLI 一致 |
| `pincontract_contract` 丢 `unresolved` | payload 加回该字段（「不猜编号」最该暴露的数据） |
| `pincontract_check` 丢 `notes` | 加 `notes` / `skippedDefines` / `conditionalMacros` |

### 六、小修

`explain` 的报错文案写「要 `check --format json` 的产物」，`check` 没有 `--format`，
实际是 `--json FILE`。用户照提示敲会直接 argparse 失败。

### 七、补规则之后才暴露的第三个洞：工具自己写出的脚名认不回来

瑞萨规则补成两位端口之后，`check` 能正确报「应写 P1004」。但跑 `fix --apply` 走完整条闭环时发现：

```
$ python -m pincontract fix fixtures/case11-renesas-ra6m-port10.json --firmware out/c22-apply --apply
+ #define BOARD_U1_SENSOR_IRQ  "P1004"
复验：剩余 0 条 error

$ python -m pincontract check fixtures/case11-renesas-ra6m-port10.json --firmware out/c22-apply
扫到 0 个引脚宏，这次一条差异都没比对
[exit 1]
```

`fix` 写出的 `"P1004"`，`scan_firmware` 自己认不出来。原因是 `normalize_pin_value` 里
只有 `_PORT_NAME`（`^P([A-K])(\d{1,2})$`，字母口）与 `_RENESAS_PIN`（`BSP_IO_PORT_xx_PIN_yy`，
FSP 宏形态）两条路，**没有一条认裸的 `P1004`**。于是：

1. `fix` 写出一个自己扫不到的脚名，复验直接退 1（「没比成」）；
2. 更糟的是这个洞在规则补上之前就存在——用户手写 `#define LED P1004` 也会被丢进 `unparsed`。

**改法**：新增 `_RA_NAME = re.compile(r"^P(\d{1,2})(\d{2})$")` 与 `"ra_name"` 归一分支，
原样大写返回（FSP 手册与符号库就是 `P1004`，不补零不去零）。这条排在 `_PORT_NAME` 之后，
两者不冲突：`PA5` 走字母口，`P1004` 走数字口。

修完重跑同一条闭环：

```
$ python -m pincontract fix fixtures/case11-renesas-ra6m-port10.json --firmware out/c22-apply --apply
已改写 1 个文件（1 处）
复验：剩余 0 条 error

$ python -m pincontract check fixtures/case11-renesas-ra6m-port10.json --firmware out/c22-apply
扫了 1 个引脚宏，发现 5 条差异
  ...（只剩 5 条 SIGNAL_MISSING_IN_FIRMWARE info）
[exit 0]
```

**教训**：`fix` 的输出必须能被自己的 `check` 吃回去。这条闭环以前只在 STM32 的 `PA5`
上验过（`_PORT_NAME` 认），换成数字端口就断。以后加任何归一分支，都要顺手跑一遍
「gen 出来 → check 回去」和「fix 改完 → check 回去」。

### 数字

| 项 | v0.22.0 | v0.23.0 |
|---|---|---|
| 单元测试 | 674 | 695 |
| 覆盖率 | 87%（4693 语句漏 631） | 87%（4763 语句漏 633） |
| 诊断码 | 50 | 51 |
| 引脚规则家族 | 9 | 9（瑞萨那条扩到两位端口） |
| 测试快照 | 11 个 | 13 个（新增 case11 端口 10/15、case12 规则缺口） |

## 第二十六轮：认不出的那半边会把另一半带坏（v0.22.0）

第六批探针换到 Infineon XMC、Silicon Labs Gecko 与 ModusToolbox。三种写法，前两种是漏收，
第三种又是假红——而且这次的假红会**教人把能编译的代码改坏**。

### 漏收一：XMC 的逗号式

```c
#define BOARD_U1_LED_CTRL   XMC_GPIO_PORT0, 4
```

`_DEFINE_RE` 把值切到第一个空白处，拿到的是 `XMC_GPIO_PORT0,` 带着逗号，没有任何归一分支接它。
端口是数字（`PORT0`），与 EFM32 的 `gpioPortA` 不是一套。

加 `_XMC_PAIR`，归一成 `P0.4`——**不补零**。nRF 写 `P0.04` 是作者自己的习惯，比较层用 `_norm`
对齐两种写法；XMC 手册统一写 `P0.4`，补零反而让人对不上自己代码里的 `PORT0, 4`。

### 漏收二：Silabs 的宏调用

```c
#define BOARD_U1_LED_CTRL   SL_GPIO_PORT_A_PIN(5)
```

整只脚是一个宏调用，端口字母与脚号都在括号里。加 `_SILABS_PIN` → `PA5`。

### 假红：端口是别名，脚号半边单独去比

```c
#define BOARD_U1_LED_CTRL_PORT     CYBSP_LED_PORT
#define BOARD_U1_LED_CTRL_PIN      5
```

`CYBSP_LED_PORT` 的定义在别的文件，本工具不做跨文件宏展开，认不出它是 `GPIOA`。
但 `5` 认得出——它被当成独立引脚 5，`check` 报「应写 PA5，固件写的是 5」。

照这条改，编不过：`_PIN` 那一半是喂给 `HAL_GPIO_WritePin(port, pin, ...)` 的纯脚号。
这是第三种假红（前两种是 NXP 数字端口捏出「引脚 1 被两个网络占用」、板卡条件编译分支判错），
共同点都是**半边能认、半边认不出**，认出的那半单独去比必错。

### 改法：与第五组共用一条路

`_skip_unresolved_port_pairs` 原来只认数字实例（`GPIO1`），本轮扩成「端口那一半推不出端口名」：

- 数字实例 `GPIO1` → 理由「端口是数字实例（GPIO1），本工具没有该家族的脚名规则」
- 别名 `CYBSP_LED_PORT` → 理由「端口是别名（CYBSP_LED_PORT），定义不在本文件里，本工具不做跨文件宏展开」

三条排除必须留着，否则会把正常写法误撤：

1. 字母口 `GPIOA` / `gpioPortA`——正常配对。
2. AVR 裸端口 `PORTB`——有自己那句「整只端口（8 只脚）」说明，别抢。
3. 名字以 `_GPIO` 结尾但值是脚号的 `APP_EN_AS_GPIO GPIO_NUM_3`——能归一成 3，是脚号不是端口。

撤整对而不是撤半边：留下 `5` 照样是「引脚 5」，假冲突只是换个编号。

`cli` 的 0 宏分支也分了两类，说清是哪种写法，不让人去查路径：

```
没扫到任何引脚宏：这份固件的引脚写成了「端口别名 + 脚号」两半（如 CYBSP_LED_PORT + 5），
别名定义不在被扫描的源码里，本工具不做跨文件宏展开，两半都没有当引脚扫描。这次校验没有意义。
```

### fix：只换编号，不换形态

`XMC_GPIO_PORT0, 6` → `XMC_GPIO_PORT0, 4`（保住数字端口与逗号），
`SL_GPIO_PORT_A_PIN(6)` → `SL_GPIO_PORT_A_PIN(5)`（保住宏调用，SDK 的 `sl_gpio_set_pin()` 才收得到）。
压成 `P0.4` / `PA5` 字面量都能编过某一半，但另一半就废了。

### 一处刻意不做

跨文件宏展开。追 `CYBSP_LED_PORT` 到 `#define CYBSP_LED_PORT GPIOA` 技术上可行，但要在整个工程
目录建宏索引、处理 `#if` 分支与 include 顺序——那是编译器干的活，做半套会在分支切换的工程上报
错位的端口。认不出就整对撤下并说清原因。

### 数字

| 项 | v0.21.0 | v0.22.0 |
|---|---|---|
| 单元测试 | 662 | 674 |
| 覆盖率 | 86%（4657 语句漏 634） | 87%（4693 语句漏 631） |
| 引脚规则家族 | 9 | 9（本轮不加规则，只加写法） |
| 固件方言组 | 五组共十二类 | 六组共十四类 |
| 测试快照 | 10 个 | 10 个（复用 case5 / case7） |

## 第二十五轮：不认可以，但不能凭空捏一条冲突（v0.21.0）

第五批探针换到 NXP。两个现象，一个是漏收，一个是**收错了反而更糟**。

### 漏收：MCUXpresso 的后缀是 `_GPIO`

```c
#define BOARD_U1_LED_CTRL_GPIO     GPIOA
#define BOARD_U1_LED_CTRL_PIN      5
```

`_HAL_HALF_SUFFIXES` 里只有 `_GPIO_Port` / `_PORT` / `_Port` / `_PIN` / `_Pin`，没有 `_GPIO`。
补一条 `("_GPIO", "port")`，位置有讲究：排在 `_GPIO_Port` 之后、`_PORT` 之前——
长后缀先试，否则 `_GPIO_Port` 会被更短的后缀抢先切成 `LED_GPIO`。
补完 `X_GPIO GPIOA` + `X_PIN 5` 正常配成 `PA5`。

担心的是 `_GPIO` 太泛，会抢走普通的引脚宏（`#define LED_GPIO 2`）。实测没有：
配对要求同文件同前缀的另一半是脚号值，`LED_GPIO 2` 没有 `LED_PIN` 陪着，落回普通引脚，
归一成 2 照常参与比对。这条单独写了用例钉住。

### 收错：`GPIO1` + `4U` 会被拆成两只假引脚

i.MX RT / LPC 的 BSP 把端口写成实例编号：

```c
#define BOARD_U1_LED_CTRL_GPIO     GPIO1
#define BOARD_U1_LED_CTRL_PIN      4U
```

原来两半各自进 `pins`：`GPIO1` 走 `_GPIO_SHORT` 归一成 `1`，`4U` 归一成 `4`。
于是 `check` 拿引脚 1 去比原理图，发现 `+3V3` 和 `LED_CTRL` 都挂在「引脚 1」上，
报 **`FIRMWARE_PIN_DUPLICATE`「引脚 1 被两个网络占用」**——一条完全凭空的冲突。
用户会拿着它去改板子，那比不认伤得多。

### 改法：整对撤下，留一句话

```python
_HAL_PORT_INSTANCE = re.compile(r"^GPIO(\d{1,2})$", re.IGNORECASE)
```

`_skip_numeric_port_pairs(scan)` 在 `_pair_stm32_hal` **之前**跑：扫一遍带 `_hal_half` 后缀的端口半边，
值是数字实例就把同 (文件, base) 的脚号半边一起撤下。

三个非显然的判断：

1. **端口半边有两个去处**。`GPIOA` 这种字母口进 `unparsed`（`normalize_pin_value` 不认），
   `GPIO1` 却被 `_GPIO_SHORT` 当引脚收进 `pins`。两处都得找，只摘一处会留下半条假引脚。
2. **撤整对，不撤半边**。只撤端口，`4U` 还留在 `pins` 里当「引脚 4」——假冲突从 1 号挪到 4 号，没解决。
3. **每个前缀留一条说明，且要指名实例**：
   `BOARD_U1_LED_CTRL 端口是数字实例（GPIO1），本工具没有该家族的脚名规则，未当引脚扫描`。
   光说「跳过」用户不知道是工具不行还是自己写错了。

`cli.py` 的 0 宏分支跟着分岔：有这条 note 就说「这份固件的引脚写成了数字端口实例 + 脚号两半，
本工具还没有该家族的脚名规则，这次校验没有意义」；没有就还是原来那句「检查路径是否指对了源码目录」。
两类情况的处置完全不同——路径写错要改命令，写法不支持要加规则——混成一句话等于两种都没说。

### 一处刻意不做

给 `GPIO1 + 4U` 编一套脚名规则。i.MX RT 的脚名是 `GPIO_AD_B0_04` 这种「实例 + 组 + 序号」三段式，
组名（AD / B / SD）与脚号不是一一对应，得查芯片的 pinmux 表。那是几 MB 的器件数据，
本工具不内置器件库；硬编一个只会对某几颗芯片对、别的全错。宁可不认。

### 数字

| 项 | v0.20.0 | v0.21.0 |
|---|---|---|
| 单元测试 | 650 | 662 |
| 覆盖率 | 86%（4600 语句漏 625） | 86%（4657 语句漏 634） |
| 引脚规则家族 | 9 | 9（本轮不加规则，只加后缀与撤对） |
| 固件方言组 | 四组共十一类 | 五组共十二类 |
| 测试快照 | 10 个 | 10 个（复用 case5 / case10） |

## 第二十四轮：PIC 的端口叫 PORTA，不叫 GPIOA（v0.20.0）

第四批探针换到 Microchip：XC8 的 `LATBbits.LATB3`、XC16/XC32 的 `PORTA.RA2`、
以及有人直接写的 `#define LED RB3`。三种写法原来全进 `unparsed`。

但这次真正的问题不是漏收，是**收错会串台**。PIC 的 `RA2` 与 STM32 的 `PA2` 只差一个字母，
如果把 PIC 的端口折成 `PA2`（看起来「统一」了），同一块板同时有 PIC 与 STM32 时，
`check` 会把两家的脚认成同一只，图板对账的 `PCB_NET_*` 成员混在一起。

### 改法

- 归一成 `RA2` / `RB3`，不折成 `PA2` / `PB3`。PIC 的 A 是 PORTA，STM32 的 A 是 GPIOA，
  两套编号体系，混成一个等于让两家的脚互相冒充。
- 正则 `^(PORT|LAT|TRIS)([A-K])(?:bits)?\.(?:R|LAT|PORT|TRIS)?([A-K])(\d{1,2})$`：
  外层 `PORT`（输入）/ `LAT`（输出）/ `TRIS`（方向）是三个不同寄存器，指向同一只脚，
  所以三者都收；`bits` 可省（XC16/XC32 不写）。
- **内外层端口字母必须一致**。`PORTAbits.RB3` 在真芯片上不存在，写错了不猜。
- 裸脚名 `RB3` 单独一条 `pic_bare`：只认 `R` 前缀，`Pxn` 留给 STM32。
- 规则表加 `pic-ra-rb`（`^R([A-K])(\d{1,2})$`，`family` 限定 `pic10` 到 `pic32`）。
  不加这条，`firmwarePin` 是空的，`check` 会拿物理脚号 5 去比 `RB3`，全假红。

### `fix` 的坑：外层也得换

`LATBbits.LATB5` 改成 `RC1` 时，第一版只换内层，拼出 `LATBbits.LATC1`——
LATB 的 SFR 里根本没有 RC1，编不过。改成外层也跟着换（`LATCbits.LATC1`）才对。
drift 用例断言「不许出现 `LATBbits.LATC1`」抓住的。

裸脚名那条也错过一次：走通用分支会输出 `"RB5"` 字符串字面量（那是给 `#define LED PA5` 用的写法），
PIC 的寄存器赋值里没有字符串。单独一条 `if re.fullmatch(r"R[A-K]\d{1,2}", v)` 直接换名字。

### 数字

| 项 | v0.19.0 | v0.20.0 |
|---|---|---|
| 单元测试 | 638 | 650 |
| 覆盖率 | 86%（4585 语句漏 625） | 86%（4600 语句漏 625） |
| 引脚规则家族 | 8 | 9（+ pic-ra-rb） |
| 固件方言组 | 三组共十类 | 四组共十一类 |
| 测试快照 | 9 个 | 10 个（+ case10 PIC18F45K22） |

### 一处刻意不加

瑞萨 RL78 的 `P13_0` 没加。它长得像 MSP430 的 `P1_2`，但 `13` 是两位端口号、`0` 是脚号，
按 `_MSP_P` 走会变成 `P1.3` 再拼个 `_0`——错得比不认更糟。要加就得单独一条正则与家族限定，
这一版先让它进 `unparsed` 并写明「认不出引脚号」。
## 第二十三轮：端口与脚号分开写，只认半边等于没认（v0.19.0）

第三组探针换了四个生态：ARM Mbed OS、瑞萨 RA + FSP、TI SimpleLink、Silicon Labs EFM32。
这四家的共同点不在语法，在**结构**：端口与脚号分两处写，或者塞进一个复合字面量。
旧版对每一家的反应都是「认出一半，另一半进 unparsed」。

| 写法 | 旧版结果 | 后果 |
|---|---|---|
| `#define LED_CTRL PA_5`（Mbed） | 进 unparsed | 整类工程零引脚 |
| `#define LED_CTRL BSP_IO_PORT_00_PIN_04`（瑞萨） | 进 unparsed | 整类工程零引脚 |
| `_PORT gpioPortA` + `_PIN 4`（TI） | 端口进 unparsed；`4` 被当独立引脚 4 | 报一条漂移，方向还可能是错的 |
| `#define LED_CTRL gpioPortA, 5`（EFM32） | 进 unparsed | 整类工程零引脚 |

TI 那条最危险。`4` 单看是合法引脚号，被收成独立引脚后 `check` 会拿它跟某只真脚比，
报出一条「编号不符」——用户照着改，改的是不存在的连接。这比漏收更坏：漏收只会说「认不出」，
误收会说「你错了」。

### 改法

- Mbed：`^P([A-K])_(\d{1,2})$` → `PA5`。下划线不是分隔符，是语法的一部分。
- 瑞萨：`^BSP_IO_PORT_(\d{2})_PIN_(\d{2})$`，端口去前导零、脚号保两位 → `P004`。
  两位定长是硬要求，`BSP_IO_PORT_0_PIN_4` 这个宏在 FSP 里根本不存在。
- TI：端口正则从 `^GPIO([A-K])$` 放宽到 `^(?:GPIO|gpioPort)([A-K])$`；
  配对逻辑原来只从 `unparsed` 收两半，现在也从 `pins` 里收脚号半边——裸数字先被 `normalize`
  收成独立引脚，配对时再摘掉。八进制口径与 `#define` 那边一致（`010` → 8，`08` 直接不配）。
- EFM32：`^gpioPort([A-K])\s*,\s*(\d{1,2})$`，一行里两个值。

### 三条不那么显然的判断

**一、瑞萨要补规则表，不能只补正则。** 第一版只加了 `renesas_bsp` 归一，`check` 立刻报四条漂移。
原因不在扫描器，在 `pin-rules.json`：RA 的符号脚名是 `P004` 这种通用形态，规则表里没有对应家族，
`firmwarePin` 就是空的，`check` 退回用物理脚号（2 号脚）去比固件写的 `P004`。
补 `renesas-ra-p`（`^P(\d)(\d{2})$` → `P$1$2`，`family` 限定 `r7fa` / `ra4m1` / `ra4m2` / `ra6m`）才是 0 差异。
家族限定不能省：同形的 `P004` 在别的厂家里是别的东西。

**二、`P004` 与 `P0.04` 不合并。** 长得像，但是两家不同的编号体系。合并会让 nRF 工程里写 `P0.04` 的脚
被认成瑞萨的 0 号口 4 号脚。只在 `_norm` 里对 `P<数字>.<数字>` 补两位（`P0.4` 与 `P0.04` 同一只脚），
不跨家族对齐。

**三、主控识别得靠型号前缀。** 这几家的符号脚名都是 `PA5` 这种通用形态，靠脚名认不出主控；
认不出主控就没有 controllers，脚名收上来也对不上任何一只脚。`roles.py` 的强词表补了
`r7fa` / `ra4m1` / `ra4m2` / `ra6m`、`msp432` / `cc13` / `cc26`、`efm32` / `efr32`。

### `fix` 的四种新形态

报得出冲突却改不了，等于没做。`_style_value` 加了 `side` 参数（`port` / `pin`），因为 TI 的两半
改法不一样：端口半边换字母（`gpioPortB` → `gpioPortA`），脚号半边只换数字（`4` → `5`），
把脚号写成 `PA5` 字面量编译不过。

EFM32 的逗号式踩了一个坑：通用 `_DEFINE_LINE` 在逗号处断，只改前半截会拼出 `"PA5" 5` 这种废行。
加了 `_EFM_LINE`（值分组用非捕获组整体咬住 `gpioPortA, 5`），`_decl_match` 顺序变成
`_EFM_LINE` → `_DEFINE_LINE` → `_CONST_LINE`。drift 用例就是为了抓这个——第一版确实错出去了。

瑞萨那条也错过一次：`BSP_IO_PORT_00_PIN_04` 的端口是**数字**不是字母，第一版按字母取，
输出成 `"P004"` 字面量。drift 用例断言「不许出现引号」才抓住。

### 数字

| 项 | v0.18.0 | v0.19.0 |
|---|---|---|
| 单元测试 | 614 | 638 |
| 覆盖率 | 86%（4510 语句漏 618） | 86%（4585 语句漏 625） |
| 引脚规则家族 | 7 | 8（+ renesas-ra-p） |
| 固件方言组 | 两组共七类 | 三组共十类 |
| 测试快照 | 8 个 | 9 个（+ case9 瑞萨 RA4M1） |
## 第二十二轮：换一批真实工程，又漏了四类（v0.18.0）

第二十一轮补了三种方言，以为够了。换四个真实工程再喂一遍，还是认不出——而且这次认不出的
是**整类工程**，不是个别写法。

### 四类整片漏收

| 工程类型 | 固件写法 | 原来为什么认不出 |
|---|---|---|
| CubeMX 生成 | `#define LED_CTRL_Pin GPIO_PIN_5` + `#define LED_CTRL_GPIO_Port GPIOA` | 配对逻辑只认 `_PORT`/`_PIN` 后缀，CubeMX 用 `_GPIO_Port`/`_Pin` |
| Zephyr / nRF | `#define LED_CTRL NRF_GPIO_PIN_MAP(0, 4)` | 端口与脚号在函数参数里，只认 `P1.02` 字面形态 |
| STM32 LL 库 | `#define LED_CTRL_Pin LL_GPIO_PIN_5` | `_HAL_PIN_VALUE` 是 `^GPIO_Pin_\d+$，多一个 `LL_` 前缀就掉出去 |
| 8051（STC/AT89） | `sbit LED = P1^0;` | 既不是 `#define` 也不是 `const`，两条路都匹配不到 |

### 改法与两处非显然的判断

- 后缀表补 `_GPIO_Port`/`_Pin`，**长后缀先试**。不排序的话 `_GPIO_Port` 会被 `_Port` 抢先切成
  base=`LED_GPIO`，两半永远配不上。
- `raw_value` 改成**直接抄固件原值**，不按后缀重新拼。CubeMX 写 `GPIO_PIN_5`、SPL 写
  `GPIO_Pin_5`、LL 写 `LL_GPIO_PIN_5`，统一成一种虽然"好看"，但工程主人对不上自己那两行。
- nRF 的字面写法**不补位**（作者写 `P1.2` 就回 `P1.2`），补位只发生在比较层
  （`_norm` 里 `P0.4` 与 `P0.04` 归一）。报告照抄原样，比较才算同一只脚。
- 8051 `sbit` 单开一条声明路，值归一成 `P1.0`；`fix` 改写时保住 `^` 位寻址形态——
  写成 `"P1.0"` 编译器直接报错。
- 顺带补 MCU 识别：`STC89C52RC`/`AT89C52`/`STC15W408AS` 原来都判不出主控，整张图没有
  controllers，`sbit` 收上来也对不上任何脚。强词表补 `stc8`/`stc12`/`stc15`/`stc89`/`at89`/`at90`，
  只认带数字的型号（裸 `stc` 会误伤存储芯片）。

### 一处 fix 的结构性改动

CubeMX 工程里配对后的宏名 `BOARD_U1_LED_CTRL` 在文件中**根本不存在**，只有 `_Pin` 与
`_GPIO_Port` 两行。所以 `plan()` 在 `_decl_match` 失配后，会遍历 `_hal_halves(c.macro)`
把两半各自找出来分开改。整行替换成 `"PA5"` 有两个后果：CubeMX 下次生成会覆盖掉；并且
「引脚掩码」与「端口基址」的语义区别被抹平，改完编译不过。

### 数字

| 项 | v0.17.0 | v0.18.0 |
|---|---|---|
| 单元测试 | 591（skipped 4） | 614（skipped 4） |
| 诊断码 | 50 | 50 |
| 覆盖率 | 86%（4446 漏 616） | 86%（4510 漏 618） |
| 新增 fixture | — | case7-nrf52840 / case8-stc89 + 6 个固件目录 |

## 第二十一轮：真实工程里长什么样（v0.17.0）

前面二十轮都在补"工具自己准不准"。这一轮补的是另一件事：**别人的固件长什么样**。

写规则表时容易犯一个错——按自己脑子里最规整的写法设计。`#define LED_CTRL 4`，干净，
一眼能认。但真实的工程不是这样：AVR 那拨人写 `PORTD2`，沁恒的官方例程写 `GPIO_Pin_5`，
Arduino 用户压根不用 `#define`，他们写 `const uint8_t ledPin = 13;`。这三种写法在旧版里
一条都认不出来——不是报错，是**静默进 `unparsed`**，用户看到的是"扫了 0 个引脚宏"。

### 三个缺口，三种成因

**AVR 寄存器名**。`PORTD2` 不是 `PD2` 的别名，它是"PORTD 寄存器的第 2 位"。但物理上就是
D 口的第 2 只脚，和原理图上的 `PD2` 是同一根铜。所以归一化必须落到 `PD2`，否则固件写
`PORTD2`、图上写 `PD2`，工具会报一条根本不存在的漂移。

同一只脚有三个名字：`PORTD2`（输出）、`PIND2`（输入）、`DDRD2`（方向）。归一化时三者
都归到 `PD2`——它们是同一根铜。但 `fix` 改号时**保留原前缀**：把 `PORTD2` 改成 `PIND2`
等于把输出改成输入，编译能过，灯不亮。那不是修编号，那是改电路。

裸 `PORTB` / `PIND` / `DDRA` 是整只 8 位口，不是某只脚。这类值单列一条跳过理由：
「是整只端口（8 只脚）不是单只脚」，而不是含糊的"认不出引脚号"——用户看到前者会立刻明白
自己写错了，看到后者只会怀疑工具坏了。

**HAL 与 SPL 的驼峰**。`_pair_stm32_hal` 原本只认 `GPIO_PIN_5`（全大写），这是 STM32 HAL 的
写法。但 STM32 标准外设库（SPL）和沁恒 CH32 的官方例程写的是 `GPIO_Pin_5`——只有首字母大写。
一个字母的差别，让整类工程一个脚都配不上。修法是把正则改成 `re.IGNORECASE`，同时认两种。

配不上对时不能猜。`LED_PIN GPIO_Pin_5` 单独出现、没有对应的 `LED_PORT`，那是半截信息，
猜个端口出来比不猜更危险。这类留在 `unparsed` 里，理由写「认不出引脚号」——它确实认不出。

配对成功之后还得收拾现场：原来 `LED_PIN` 认不出时会记一条 note「认不出引脚号，已跳过」，
配上对之后这句话就成了假话——pins 里明明有 LED。所以配对后按 `文件:行号 宏名` 前缀把
对应的 note 摘掉。报告里同时出现"认不出 LED_PIN"和"LED 在 PA5"，用户只会觉得工具在胡说。

**C 常量声明**。Arduino 生态里 `const uint8_t ledPin = 13;` 是标准写法，比 `#define` 还常见
（有类型检查）。扫描器原来只认 `#define`，这类工程直接 0 命中。

加这条时最危险的不是"认不出"，是"认太多"。三条收窄，每条都对应一个真实的误判：

- **函数体内的常量不收**。`const int i = 0;` 在循环里满地都是，收进来就是一片指向"脚 0"的
  假冲突。目录扫描时记 note 说明跳过了，单文件扫描不啰嗦。
- **没有 `const`/`constexpr`/`static` 的变量不收**，除非名字一眼是引脚。`int count = 0;`
  是个计数器，随时会变；`int ledPin = 13;` 是老 Arduino 的标准写法，名字摆在那儿，收。
- **名字不像引脚的不收**。`const int bufferSize = 64;` 收进来就是"引脚 64"，一条假红。
  假红比漏收更伤——漏收用户会发现"这个宏没扫到"，假红会让用户开始不信整份报告。

名字词表最后长这样：`PIN|GPIO|IO|LED|BTN|BUTTON|BUZ|BUZZER|RELAY|SSR|REED|SDA|SCL|MOSI|MISO|
SCK|CS|TX|RX|TXD|RXD|SWDIO|SWCLK|SWO|RESET|NRST`，外加 Arduino 驼峰尾缀（`ledPin`/`btnPin`）。
`SDA`/`SCL` 那组是写完才发现漏的——`BOARD_U1_I2C_SDA` 这种名字，去掉 `BOARD_U1_I2C_` 前缀
只剩 `SDA`，不在词表里就整条漏收。

### 判断顺序也是设计

改这条时把判定顺序调了一遍。原来是"没有 const 且名字不像 → 跳过"，结果是
`const int bufferSize = 64` 被当引脚 64（有 const，所以不跳），而 `int retry_count = 3`
被静默跳过（没 const 且名字不像）。两个都不对。

现在的顺序是：**先看是不是在函数体内**（是就跳过并记 note）→ **再看名字像不像引脚**
（不像就跳过，有 const 才记 note，没 const 静默）→ 最后才入库。先排除最确定的噪声，
再判断模糊的，剩下的才当引脚。这个顺序不是随便排的，是先排除确定性高的假阳性。

### 实测

三份真实写法各配一份对准的快照，`check` 全部 0 条差异：

```
$ python -m pincontract check fixtures/case5-stm32f103.json --firmware fixtures/firmware/avr-attiny
  注意 fixtures/firmware/avr-attiny/app_pins.h:17 LED_PORT = PORTB 是整只端口（8 只脚）不是单只脚，未当引脚扫描，已跳过
扫了 4 个引脚宏，发现 0 条差异

$ python -m pincontract check fixtures/case5-stm32f103.json --firmware fixtures/firmware/ch32-spl
扫了 4 个引脚宏，发现 0 条差异

$ python -m pincontract check fixtures/case1-esp32s3-clean.json --firmware fixtures/firmware/arduino-const
  注意 ...:17 delayMs 在函数体内声明，未当引脚扫描（只收文件级常量）
  注意 ...:18 counter 在函数体内声明，未当引脚扫描（只收文件级常量）
扫了 4 个引脚宏，发现 0 条差异
```

改号也验过。`avr-attiny-drift` 四条各差一号，`fix --apply` 后：

```
--- app_pins.h:8
- #define BOARD_U1_LED_CTRL   PORTA4
+ #define BOARD_U1_LED_CTRL   PORTA5
--- app_pins.h:9
- #define BOARD_U1_BUTTON     PINB1
+ #define BOARD_U1_BUTTON     PINB0
--- app_pins.h:10
- #define BOARD_U1_I2C_SCL    DDRB5
+ #define BOARD_U1_I2C_SCL    DDRB6
--- app_pins.h:11
- #define BOARD_U1_I2C_SDA    PORTB6
+ #define BOARD_U1_I2C_SDA    PORTB7

已改写 1 个文件（4 处）
复验：剩余 0 条 error
```

四条的前缀全部保住：`PORT` 还是 `PORT`、`PIN` 还是 `PIN`、`DDR` 还是 `DDR`。要是统一改成
`PA5`，编译能过，但那四行代码的语义全变了。

Arduino 常量那条验的是另一件事——改完不能把分号吃掉：

```
- const uint8_t BOARD_U1_LED_CTRL = 4;   // 该改成 7
+ const uint8_t BOARD_U1_LED_CTRL = 7;   // 该改成 7
```

值的分组如果包含分号，改出来会变成 `= 7   // 该改成 7`——分号没了，编不过。

### 数字

| 项 | v0.16.0 | v0.17.0 |
|---|---|---|
| 单元测试 | 569（skipped 4） | 591（skipped 4） |
| 诊断码 | 50 | 50 |
| 覆盖率 | 86%（4367 语句漏 605） | 86%（4446 语句漏 616） |
| 新增文件 | — | tests/test_round20_dialects.py（22 条）+ 5 份方言 fixture |
| 成片 | 17 幕 3 分 50 秒 | 逐字节相同（结尾页不写数字） |

## 第二十轮：给 Agent 的接入口（v0.16.0）

工具能不能被 Agent 用，和工具本身准不准，是两件事。这一轮只做前一件：加一个 stdio 上的
MCP server，让 Cursor / Claude Code / Codex / DSH 这类客户端能把引脚契约当结构化数据取走，
而不是让模型去 shell 里敲命令再解析 stdout。

### 为什么不用官方 mcp SDK

这个仓库从第一天起零依赖，`pip install` 之后不装任何第三方包就能跑。`pip install mcp` 会把这条
承诺打破，而 stdio 传输的协议面其实很小：一行一条 JSON-RPC 消息，stdout 只写合法消息，EOF 退出。
所以 `pincontract/mcp_server.py` 手写了协议层，214 条语句。

代价是协议细节得自己扛。四个地方刻意做对：

- **stdout 不许被污染**。工具实现里任何一处 `print` 都会插进协议流，客户端解析直接崩。
  `cmd_mcp` 在起 `serve()` 之前把 `sys.stdout` 接到 stderr，工具照常 print，日志进 stderr，
  协议流只剩 JSON。这是"看起来能跑、客户端连不上"最典型的坑。
- **工具级失败用 `isError:true`，不抛 JSON-RPC error**。协议把两者分得很清楚：前者是"工具跑了
  但没成功"（路径写错、固件扫不动），客户端会把文字交回模型让它自己纠；后者是协议层坏了，
  客户端通常直接断开。
- **固件扫不动必须报错，绝不回空冲突列表**。`pincontract_check` 在 `scan.ok` 为假、或认出
  0 个宏时直接 `isError`。空列表在 Agent 眼里等于"固件是对的"，代价是一版板——这正是
  第十九轮那类假绿在 Agent 语境下的变体。
- **版本协商按客户端回**。客户端报 `2024-11-05` 就回那个，报了个不认识的才回最新的
  `2025-06-18`，不回"我支持的列表"。

### 五个工具

| 工具 | 干什么 |
|---|---|
| `pincontract_contract` | 快照 → 每脚角色、网络、可分配性、信号方向 |
| `pincontract_gen` | 生成头文件 / 引脚表 / pio / HAL / Zephyr / Arduino，可直接写盘 |
| `pincontract_check` | 固件宏回校原理图，逐条冲突带 `expected` 字段 |
| `pincontract_diff` | 两份快照的改版变更清单 |
| `pincontract_errors` | 诊断码百科 |

### 测试怎么证明它真能用

`handle()` 设计成纯数据进数据出，不起子进程就能测协议层——23 条用例覆盖版本回声、未知方法
-32601、`jsonrpc` 非 2.0 的 -32600、通知零响应、`serve()` 往返与解析失败 -32700。

一条踩过的坑值得记：漂移用例最初用 `case1` 快照配漂移固件，断言 `PIN_NUMBER_MISMATCH`，
跑绿了——但那是假绿。`case1` 里 `LED_CTRL` 本来就在 `U1.4`，固件写 4 是对的，断言能过
纯属巧合（别的码碰巧也报了）。换成 `case2-esp32s3-repin`（LED_CTRL 已挪到 `U1.7`）才真正
复现，并断言 `expected == "7"`。用例跑绿不代表测到了东西。

CI 里加了一步 `python -m pincontract mcp --selftest`：握手、列工具、调一个工具。README 写
"支持 MCP" 没有成本，协议层坏了客户端只会看到连不上，这一条让"支持"变成可核验的。

### 数字

| 项 | v0.15.0 | v0.16.0 |
|---|---|---|
| 单元测试 | 546（skipped 4） | 569（skipped 4） |
| 诊断码 | 50 | 50 |
| 覆盖率 | 87%（4141 语句漏 554） | 86%（4367 语句漏 605） |
| 新增文件 | — | pincontract/mcp_server.py（214 语句，自身覆盖 80%）+ tests/test_mcp_server.py（23 条） |
| 成片 | 17 幕 3 分 50 秒 | 逐字节相同（结尾页从不写数字，旁白说「五百多条」） |

覆盖率从 87% 掉到 86% 是加了 214 行新代码、只补了协议层用例的结果。

成片这一轮没变：结尾页从来不写测试数，旁白那句是「五百多条」，所以 546→569 不需要重录。
重录过一遍，输出与上一版逐字节相同（`git hash-object` 一致），留着即可。mcp_server 自身 80%，
没盖到的是参数类型校验的边角分支和 `selftest()` 里的打印分支——那些分支靠 CLI 子进程跑，
单测里不值得为它起进程。

## 第十九轮审计：测试全绿但工具在骗人（v0.15.0）

这一轮的问题不是"某个功能算错了"，而是**测试给错误的信心**：546 条用例全绿，但六处
关键路径在真实场景下给出的是"看起来正常的错答案"。每处都补了针对该形态的回归用例，
而不是只补一条"能跑通"的用例。

### 1. 证据链假绿（最严重）

`selfcheck --with-evidence` 把立项自证报告写到 `out/ai-evidence.md`，而 `tools/render_site.py`
读的是 `docs/AI-EVIDENCE.md`。CI 跑完 selfcheck 再跑 `render_site --check`，两边看的不是同一份
文件——代码和证据变了，在线页的证据表可以一动不动，CI 仍然绿。

- `cli.py` 的 `--with-evidence` 默认写 `docs/AI-EVIDENCE.md`（`--evidence-out` 可覆盖）。
- 新增 `tools/check_fresh.py`：重跑 evidence 到临时目录，抹平"生成时间/耗时"两行后与仓库里那份
  逐字比对，不一致打前 5 处行差并退出 1。CI 在 `render_site --check` 之后加这一步。
- `tests/test_evidence.py::test_docs_ai_evidence_in_sync` 原来只断言"每个 claim id 出现过"，
  所以 `gen.py`、`check.py` 这种不存在的实现路径能长期绿。现在逐行比对 impl / command /
  quote 前 20 字，并断言 LF 与"14/14 条兑现"。

### 2. 元数据回填被当成器件替换

`capture.enrich_names` 会把 `={Manufacturer Part}` 换成库型号、补上 supplierId。两份快照
一份是在 `sch list` 失败时抓的、一份回填成功，`diff` 就把所有器件报成 `COMP_REPLACED`，
`impact` 再把冲突按位号挂过去，报告立刻变得没法看。

`schdiff._split_attr_diff` 拆成两类：identity（footprint / componentType / 真名换真名）→
`COMP_REPLACED`；meta（supplierId、占位符或空名→真名）→ 新码 `COMP_METADATA_CHANGED`(info)，
消息里明写"不算换料"。

### 3. 采集溯源在多页/单页都可能丢

- `--page P1` 只把 page 用在 `sch read` 的参数上，没写进快照 body；而 `sch read` 的 body
  本身没有 page 字段，context 里只有 documentUuid。结果头文件 banner 的"图页"变成 UUID。
- `merge_pages` 返回 `{"result": body}`，把外层 context 整块丢了——`--all-pages` 不带
  `--project` 时 history 里的工程名退成 `-`。

`capture.stamp_provenance(body, project, page)` 抽成独立函数（能被单测直接调），单页与多页
分支都显式写 `project` / `page`；多页合并把各页 context 用 setdefault 合回去。

### 4. ingest 不校验 net 成员

`nets[].pins` 里的 `U1.9` 就算 U1 只有 1 个脚也照收。后果是两侧用的不是同一份成员表：
契约的 signals 从器件脚构建，幽灵成员完全消失；`pcbcheck` 却直接拿 `snapshot.nets` 对板，
幽灵成员参与对账——可能出现"契约没这条信号、PCB 却说缺/多"。

现在 ingest 建 `known_pins` 集合逐条校验：幽灵剔除并记 `NET_MEMBER_GHOST`(warn)；
整条网的成员全是幽灵时整条丢弃（`net_dropped`），因为那只脚在器件上根本不存在。

### 5. 空固件列表当"扫过且干净"

`impact.analyse(firmware_pins=[])` 走 `if firmware_pins:` 直接跳过比对，报告写"没有新冲突"。
CLI 有 guard，库调用没有。现在空列表等价于"扫了但一个宏都没认出"：`firmware_scanned=False`，
渲染时明写"固件侧一条都没比对"。

### 6. 畸形块与身份不明

- `"pcb": "oops"` 或 `[]`：`isinstance(pcb_body, dict)` 为假，`pcb_capture_failed` 判成 False，
  静默当"没启用 PCB 对账"。现在非 dict 的 pcb 块一律按 `PCB_CAPTURE_FAILED` 处理。
- 同 designator、两边 `primitiveId` 都是空串：`seen[designator] == primitive_id` 成立，
  两个真实不同的器件被当"分段导出"合并，只给一条 warn。空 id 证明不了是同一器件，
  现在报 `DUPLICATE_DESIGNATOR_NO_ID` 要求人工确认。

### 顺手修的两处

- `roles.is_rail_net` 的全局兜底含 `gnd`，`MY_GND_PLANE` 这类自定义地掉进"电源"，接在上面
  的脚 role=power。电源兜底收窄到 vcc/vdd/vss/vbat/vbus，`is_ground_net` 另加
  `(^|_)GND(_|$)` 兜底（`GND_SENSE` 这种采样名不误判）。
- `--rules` 指到目录：Windows 上 `read_text` 抛 PermissionError，报成"读不到：[Errno 13]
  Permission denied"，会把人引去查权限。现在直说"这是目录不是文件"。

### 数字

| 项 | v0.14.0 | v0.15.0 |
|---|---|---|
| 单元测试 | 517 | 546（skipped 4） |
| 诊断码 | 46 | 50 |
| 覆盖率 | 86%（4075 语句漏 553） | 87%（4141 语句漏 554） |
| 成片 | 17 幕 3 分 50 秒 | 同长，结尾页 517→546 |

新增 `tests/test_round19_audit.py`（32 条）专测这一轮的六类形态。其中两条踩过坑值得记：
`capture.main()` 读 `sys.argv` 而不是收 argv 参数，测试要 `mock.patch.object(sys, "argv", ...)`；
只挡 `gate`/`run_cli` 不够，`main()` 开头的 `find_cli()` 在没装 EDA 的 CI 机器上会直接
SystemExit，本地因为装了 CLI 一直绿——这个 bug 是 CI 抓出来的。

## P0 功能：基线 / 改版影响 / HTML 看板（v0.4.0）

评审第二轮之后，工具"抓错"这件事已经比较可信了；这一轮转向"能不能真干活"。
三项都不改变判定逻辑，只改变人怎么用它。

### 基线（`check|fix --baseline FILE` / `--write-baseline FILE`）

老工程第一次接进 CI，几百条历史漂移会一起变红。没人会去修那几百条，于是第一件事
是把 CI 关掉——这套工具就白写了。基线把"现在这批"记下来，之后只报超出这批的。

- 指纹 = sha1(code, macro, net, firmwarePin, schematicPin) 前 16 位。**故意不含行号与
  文件路径**：宏从 app_pins.h 搬到 board_pins.h、上面插了几行，同一条问题还是同一条，
  不该因为搬家重新变红。**含 firmwarePin**：同一个宏从写错 4 改成写错 5，是新的错。
- 写基线记的是**当前全量**，不是"上次基线之外的部分"——否则基线一层套一层，永远收敛不了。
- 写的那一次照常报全量（人得看见自己签收了什么）。两个开关同时给时，读的是磁盘上
  那份**旧**基线、写的是当前全量，一次命令完成"按老账报 + 签收新账"。
- 压掉的条数与其中 error 数照打（`基线压掉 N 条历史冲突（其中 error M 条）。这些仍然
  存在，只是这次不拦。`）。压掉不等于没发生。
- 基线会腐烂：基线里有、这次没出现的条目单独报 stale 并最多列 10 条，提示删掉。

### 改版影响（`impact OLD.json NEW.json [--firmware DIR]`）

`diff` 回答"图改了什么"，`check` 回答"固件对不对"，评审真正关心第三句：
**这次改版要我改几行代码**。`impact` 把两份快照都跑一遍 check，用指纹做差集，
把"改版带来的新冲突"与"改版前就有的"分开列，并把每条新冲突挂到具体那条图上变更。

- 一条冲突只挂一条变更（`claimed` 去重），否则主控位号 U1 出现在几乎每条冲突里，
  按位号兜底会把所有变更都摊上同一批冲突。位号兜底只在器件增删换时生效。
- 归属顺序：先让"新接入网络"那条抢，再按位号；挂不上的孤儿冲突单列成
  `UNATTRIBUTED`，不藏。
- "应改成"列取的是补丁新行里的值（固件脚名/编号），不是物理脚号。
- 退出码只看这次改版引入的冲突，改版前的老账不卡这次改版。

### HTML 看板（`gen|check|impact --html FILE`）

自包含单页：CSS 全内联，无 CDN、无字体、无 JS、无 SVG，div+flex 画格子。理由很实际——
评审和同事的机器可能没网。
统计卡（主控/可分配脚/已接信号/空闲脚/未解析/error/warn）+ 角色图例（只列实际出现的
角色）+ 每个主控的脚格子（悬空脚虚线加"悬空"字样）+ 信号表 + 差异表 + 本次变更表 +
待处理（issues 与 unresolved）。footer 写版本与规则表 sha256，便于对账。

测试 223 → 251（P0 三项 28 条：指纹不受行号影响、同宏改值算新错、写读语义、stale、
新旧冲突分离、归属唯一、应改成取固件脚名、看板自包含无外链、外部字符串转义）。

## P1 功能：watch / 补丁包 / 规则体检 / 生态导出（v0.5.0）

P0 解决"人怎么看"，P1 解决"天天用起来顺不顺手"。四项都是小刀，切口选得很保守：
能不引入依赖就不引入，能不替人做决定就不替。

### `check --watch`

保存即重跑，不用来回敲命令。**是轮询，不是文件系统事件**：inotify / FSEvents 要么装
watchdog，要么自己写一堆平台分支；全项目承诺零依赖（评委机器裸跑 `python -m pincontract`
就行），为这点体验引入依赖不划算。实现上按 `(st_mtime_ns, st_size)` 双指纹比较——
只比 mtime 会漏同一秒内的两次保存。超时返回 `([], now)` 而不是抛异常，调用方自己决定
是否继续。每轮只列前 5 个变化的文件名，免得刷屏。

### `fix --patch FILE` / `--backup-dir DIR`

不想让工具直接改文件的人，现在可以先出补丁、自己 review 再打。

- 补丁用 `difflib.unified_diff` 生成，不手拼 hunk —— 自己算行号偏移是这类工具最容易
  出错的地方，标准库已经把这块做对了。
- **写补丁必须用 `write_bytes`，不能用 `write_text`**：Windows 上 `write_text` 会把
  LF 翻成 CRLF，补丁里凭空多出一堆行尾差异，`git apply` 直接判 patch does not apply。
  实测踩过。
- diff 的行只去尾部 LF、保留 CR，CRLF 工程才打得动。
- `--backup-dir` 先 `shutil.copy2` 备份（同名加 `.1` / `.2` 后缀）再写，备份失败就跳过
  这个文件并在 `skipped` 里说明，不冒险。
- 写完把文件重读一遍逐行对账：写成功不等于改对（磁盘满、杀毒回滚、编辑器盖回都见过），
  对不上进 `mismatched`，命令返回 2。

### `rules` / `rules --snapshot X --init -o draft.json`

规则表是这套工具唯一的知识来源，写错一个正则不会立刻炸，要跑到那只脚才炸；漏一条规则
的表现是一堆 unresolved。所以规则表本身也得能被检查。

- `rules check`：正则能不能编译（**探测范围必须含 familyRules 里的 `match.pinName`**，
  第一版只查顶层三个键，藏在 match 里的坏正则一条都报不出来）、id 是否重复、必填字段、
  以及按需编号脚的覆盖率。最后再走一遍 `RuleSet.load` 兜底。
- 覆盖率的分子分母都用 `_needs_number()` 口径：unresolved 的脚 + assignable 但推不出
  编号的脚 + spare 但推不出编号的脚。理由是第一版只按 assignable/spare 筛，结果
  PA5 明明接着 LED_CTRL 却不在缺口里 —— 接在信号网络上、正因没规则才推不出编号的脚，
  `assignable` 恰好是 False。这是最该补的脚，却被筛掉了。
- `rules --init`：按脚名字母前缀聚类出草案（PA + 数字 → PA 加捕获组）。带点号的
  nRF 形态（P1.02）、解析不出的怪形状进 `needs-manual`，`pinName` 用一个永不命中的
  占位 —— **宁可留个空让人填，也不猜**。
- 草案写新文件、不动原表：自动生成的规则得人看一眼才进主干。

### `gen --zephyr` / `gen --arduino`

同一份契约能导到别的生态，就不用维护第二份引脚表。

- Zephyr overlay：devicetree 节点 + 别名，`gpio_pin_configure_dt()` 直接用。只导
  assignable/spare 且有网络的脚 —— 电源、地、固定功能脚在 Zephyr 里由 SoC pinctrl
  和板级 dts 管，写进去反而冲突。网络名以 `_N` 结尾、`N_` 开头或等于 NRST/RESET 的
  自动给 `GPIO_ACTIVE_LOW`。
- Arduino `pins_arduino.h`：`static const uint8_t PIN_X = n;`。
- 两家踩的是同一个坑：脚名解析不出来就写注释承认，不许猜。Zephyr 猜错端口编译能过但
  灯不亮，比报错难查得多；Arduino 的引脚编号在 esp32 / stm32duino / nRF52 core 上含义
  不同，生成物头部明确写了"这是芯片脚号，跨 core 前先核 variant.h"。

测试 251 → 296（P1 四项 30 条 + 评审补 12 条：同秒保存靠 size 识别、diff 保留 CR、备份+写后自检、
坏正则报错、重复 id 报 warn、覆盖率口径、草案不覆盖已有前缀、P1.02 落 needs-manual、
四种脚名解析、overlay 只导信号脚、带 _N 的给 ACTIVE_LOW、arduino 不可解析只出注释、
同一只文件换写法不算变化、watch 三种失败面、impact 扫失败/未给固件/扫成功三态、
基线同路径不自吞、基线等价写法也认得出）。

## 评审提出的四条（v0.5.1 修）

发版之后再看一轮，四条里有两条是"看着更绿、其实更空"，这类比报错危险：

- **impact 假绿（已修）**：`--firmware` 指到不存在的路径时，原来只往 stderr 打一句警告、
  退出码 0，报告里照写"新增冲突 0 条"。这和"真的干净"输出一模一样。改法是给
  `ImpactReport` 加 `firmware_scanned` / `firmware_note`，报告正文里明写
  「固件没有扫成功，这一份只覆盖图侧变更」，退出码回 1（不完整），与 0（扫了且干净）、
  2（扫了有新错）三态分开。没给固件时是第三种措辞「没有给固件目录」。
- **baseline 同路径自吞（已修）**：`--write-baseline X --baseline X` 先写后读，2 条新账
  被自己压掉、exit 0。加 `_same_path` 用 `resolve()` 比对（`X` 与 `./X` 也认得出），
  命中就只写不读并明确提示。正常用法（写新的、读旧的）不受影响。
- **watch 首轮失败挂死（已修）**：没给 `--firmware` 时先报一句错，然后进空指纹永久等待
  （实测 timeout 124）。现在首轮返回 1（输入/扫描问题）就不进循环——这类错误不会因为
  文件改动自己好起来；返回 2（有冲突）才是该盯着的东西，继续监视。另外空指纹也当场退出。
- **README 两处口径（已改）**：补丁打法是 `patch -p1`（实测 `-p0` 报
  `error: b/app_pins.h: No such file or directory`，a/ b/ 前缀就是 -p1）；
  case5 用内置规则表已经 100% 覆盖、不会生成草案，`auto-pa`/`auto-pb` 得换一张薄表才出。

## Action 两个低危尾巴（历史 v0.6.2 修）

v0.6.1 的白名单没堵死注入面：`${{ inputs.x }}` 是 GitHub 在 bash 解析之前做的
**文本替换**，`REF="${{ inputs.install-ref }}"` 里塞 `$(touch x)v0.6.1` 会先执行
命令替换再进白名单——白名单看到的已经是执行后的字符串。修法是评审指的正道：
输入走 `env:` 传进 bash（env 值是字面量，`$PC_INSTALL_REF` 引用时不执行任何
东西），白名单再拦形状。WSL 实测：注入串经 env → BLOCK；tag / 40 位 commit →
PASS。

另一条是日志：`echo "pincontract check *" "$@"` 里 `$@` 恒为空，排障时永远
显示 check *。改打 `${ARGS[*]}`，日志显示真实参数。

回归：行为用例 BP_* 全部改成 env 注入（与 action.yml 同一条路径），新增
`test_log_line_shows_real_args` 锁日志；静态断言禁掉内联赋值与内联 if 回潮。
测试 324 → 325（当时的历史数，当前见文首口径）。
## Action 加固与页脚（v0.6.1 修）

评审三条：Action 空格路径会断、install-ref 有注入面（低）、页脚 64 位 sha 在
375px 屏横向溢出。前两条卡真实用法，第三条顺手。

- **action.yml 参数改 bash 数组**：`ARGS=("$PC_SNAPSHOT" --firmware ...)`，
  展开时引号包裹（`"${ARGS[@]}"`）。`/tmp/a b/snap.json` 不再被拆成两个参数。
  可选入参（rules/baseline）也换成 `ARGS+=(...)`。
- **install-ref 白名单**：ref 原样进 pip 参数、没有转义可用，改用形状白名单——
  只放行 `vX.Y.Z` 形式的 tag 与 40 位 commit，其它一律 `exit 1`。注入面收掉。
- **页脚**：`footer` 加 `overflow-wrap:anywhere`，64 位 sha 在 375px 屏自动换行，
  四页 `scrollWidth` 回到视口宽。
- **新文件 tests/test_action_hook.py（6 条）**：action.yml 静态结构（数组化、
  白名单、可选参引号）+ pre-commit hook 声明 + bash 行为等价片段（空格路径保持
  一个参数、注入被 BLOCK、tag/commit 被 PASS）。行为用例在 WSL 环境自动跳过
  （WSL 会占住临时目录且与 CI 行为不一致），CI 的 ubuntu / Git Bash 真跑——
  这是 action 壳第一次被自动化测试覆盖。

回归 +6，测试 318 → 324（本机 321 passed / 3 skipped）。
## 展示与 CI 三件套（v0.6.0 新增）

按评审建议挑的三件：README 首屏、看板 v2、GitHub Action。一个抓第一印象，
一个抓演示效果，一个证明真能落地。

### README 首屏

徽章行（CI / Python 3.10–3.13 / 版本 / MIT）+ 17 秒高光 GIF（从十六幕演示视频
145.5–163s 剪出「改版漂移被拦住 → fix 改对」全流程，palettegen 两遍法压到
231 KB）+ 看板截图（浅色上半页）+ 目录。顺带修正 Pages 数据（16 幕 /
3 分 27 秒 / 6.1 MB）。

### 看板 v2

四件事：深色跟随系统（`prefers-color-scheme:dark` 全套变量）、打印样式
（`@media print`）、页内筛选框（输入 LED / GND / PA5 即时过滤脚卡片与表格行，
无命中时提示）、窄屏横向滚动 + 桌面（≥900px）表头吸顶。颜色从内联 style 换成
`.pin-role-*` 类，浅深两套。仍然单文件零外链——筛选脚本是内联的，断链风险为零。

### GitHub Action + pre-commit

`action.yml`（composite）：`uses: wdfdsyhb/pincontract@v0.6.0`，入参
`snapshot` / `firmware` 必填，`rules` / `prefix` / `baseline` / `install-ref` 可选；
退出码 0/1/2 都红，报告全文进 log。`.pre-commit-hooks.yaml`：`pincontract-check`，
提交前当场对账。两处的接入示例都写在 README 第九节。

回归 +2：`test_dashboard_v2_dark_print_filter_scroll`（深色 / 打印 / 筛选 / 横滚 /
角色类）与 `test_self_contained` 收紧（内联 `<script>` 放行、外链引用仍禁）。
## 冲突来源分流（v0.5.6 修）

v0.5.5 把组合场景的呈现修对了，但分流时只认了「PCB 与非 PCB」一刀：空宏场景下
凡是有冲突就标「图板对账/图板冲突」。评审拿 case3 一试就露馅——6 条
CONTRACT_MULTI_CONTROLLER_PIN_ON_NET 是契约生成阶段判出来的（两个主控抢同一条
线），跟 PCB 快照没关系，却被三个渲染层统一标成图板。

修法是评审给的那句「按前缀分流」：

- `lint.conflict_source(code)`：`PCB_` 前缀 → `pcb`，`CONTRACT_` 前缀 →
  `contract`，其余 → `firmware`。其余的码（PIN_*、SIGNAL_*、MACRO_* 等）都必须
  有固件宏参与才会产生，空宏场景不会出现，归固件类是准确的。
- 终端：单一来源说「另有 N 条图板对账差异」或「另有 N 条契约规则差异」，
  混合来源逐类列出条数。
- markdown：全 PCB 照旧「图板对账的差异（靠 PCB 快照算出来，与固件无关）」，
  全 CONTRACT 改说「契约规则的差异（契约生成阶段判出来的，与固件和 PCB 都无关）」，
  混合时笼统写「与固件无关的差异」。
- 看板统计卡：全 PCB 标「图板冲突」，全 CONTRACT 标「契约冲突」，混合标「冲突」。

回归 +1：case3 + 空宏时终端 / MD / 看板三路都写「契约」、都不再出现「图板」；
case4（全 PCB）那条旧回归保证没被这次分流连坐。

测试 316 → 317。
## 组合场景口径（v0.5.5 修）

上一轮把「空扫」和「只有老账」各自修对了，这一轮评审拿两个组合场景一试，
露的还是同一类洞：**提前返回把别的数据一起滤掉**。

1. **空宏 + PCB 快照**：终端先说「一条差异都没比对」，紧跟着又列 3 条 PCB 冲突；
   JSON / HTML 里是 3 条（2 error + 1 warn），而 markdown 因为 `macros == 0`
   在开头就 `return`，把这 3 条全藏了。图板对账是靠 PCB 快照算的，跟固件扫没扫到
   一个字都不相干，不该被固件那边的「没核对」连坐。
2. **零变更 + 仅老账**：`impact` 两份快照完全一样时 `impacts` 为空，HTML 的卡片
   标签靠 `diff_view or impacts` 推，于是退回「固件冲突（error）」并给一张绿色 0，
   可下面表里还挂着 1 条 ERROR；markdown 与终端则因为「没有变化」提前返回，
   连那 2 条老账明细都不列。

修法：把「没核对」和「没有数据」当两件事分别处理。

- `cli._conflict_markdown`：删掉 `macros == 0` 时的提前 `return`，只写一句
  「扫描宏 0 个：固件侧没有核对」；只有当 `conflicts` 本身为空才 `return`
  （文案按有没有宏二选一）。有图板冲突时先写一行
  「下面是图板对账的差异（靠 PCB 快照算出来，与固件无关）：」再出表。
- `cli.cmd_check` 终端：空宏但有图板冲突时改说
  「扫到 0 个引脚宏（固件侧没有核对）；另有 N 条图板对账差异」，不再说「一条都没比对」。
- `report_html` 统计卡加第三态：`conflicts_given and conflicts` 时照样印数字，
  但标签必须写「图板冲突（error）/（warn）」——印数字是对的，标成固件冲突才是错的。
  既没核对又确实一条都没有时才印「未核对」。
- `impact.render_markdown`：`changes` 为空不再 `return`，写一句「图侧没有任何变更」，
  老账那一节照常输出；结尾结论句的成立条件从 `changes` 放宽到
  `changes or old_conflicts`——老账还在，就别说「改版没有引入新的固件冲突」收尾。
- `cli.cmd_impact` 显式传 `diff_view=True`：零变更时 `impacts` 为空，光靠它推不出
  「这是改版页」，卡片标签会退回「固件冲突」。

回归测试 +2（组合场景各一条，四路一起断言）：空宏 + case4 时终端 / MD / HTML 都带着
图板冲突且都写明「图板」；零变更时 MD 仍列老账、HTML 卡是「新增冲突（error）」而
不是「固件冲突（error）」。

测试 314 → 316。
## 单一数据源收口（v0.5.4 修）

上一轮把数字藏对了，这一轮发现藏的地方不对——判定还是散在四处各写一遍。
评审给的判词很准：「同一份数据，四种呈现两种说法」。

两处具体症状：

1. **check 扫 0 个宏**：终端说「一条差异都没比对」，却又列了 4 条
   `SIGNAL_MISSING_IN_FIRMWARE`；JSON / HTML 里也有这 4 条，只有 markdown 因为
   `macros == 0` 提前 return 把它们藏了。同一份结果四种呈现两种说法。
2. **impact 只有老账**（`case2 → case1` + `esp32s3-drift`）：markdown 与 JSON 都
   列着 1 条改版前就有的冲突，HTML 只收到 `new_conflicts`（空），于是绿色 0、
   连「改版前」那一节都没有。

修法不是每个渲染器各自决定藏不藏，而是**把判定收敛到 `lint.check` 一处**：

- `lint.check(..., firmware_read: bool = True)`。第 3 段（「原理图有信号但固件没接」）
  在 `firmware_read` 为假时整段不跑——0 个宏不是「固件里没有对应宏」，是根本没查。
  于是四种呈现拿到的是同一份 0 条，谁都不用再自己删。
- `cli.cmd_check` 传 `firmware_read=bool(scan.pins)`；`cmd_fix` 首轮与复验两处同样传；
  `impact.analyse` 的两处 `lint_check` 传 `firmware_read=True`（那条分支只在真扫到宏时才进）。
- `report_html.render_html` 新增 `old_conflicts`：改版页第二张卡「改版前已有」
  （kind=warn）+ 单独一节表「改版前就有的冲突（与本次改动无关）」。
- 改版页的前两张卡标签改成「新增冲突（error）/（warn）」——它们本来就只算新冒出来的，
  叫「固件冲突」会跟下面那张老账卡打架。`diff_view` 由 `impacts` 或显式参数决定。

回归测试 +7：`firmware_read=False` 不产第 3 段、空宏时 JSON/MD/HTML/终端四路都是 0 条、
impact 只有老账时 HTML 出「改版前已有」卡与表、check 看板标签仍是「固件冲突」、
`fix` 空宏时与 `check` 同口径退 1 并点出 `FIRMWARE_NO_PINS`（此前会算成「没有可修项」退 0）。

测试 307 → 314。

## 展示层三态收口（v0.5.3 修）

上一轮把判定逻辑修对了，但报告里的数字还按老样子印——判定说「没核对」，
统计卡却挂着绿色的 0。评审那句话点得准：数字会被当成结论读。

- **markdown 摘要行（impact）**：`- 新增冲突 {n} 条；改版前就有 {m} 条` 原先不看
  `firmware_scanned` 就印数字。现在只有 `is True` 时才印数字，其余一律
  `- 新增冲突：未核对；改版前就有：未核对`。
- **HTML 统计卡**：没核对时两张卡显示「未核对」（`.stat.muted` 灰字），不再出
  绿色 0。`conflicts_given` 单独记「调用方到底传没传冲突列表」，`gen` 出的看板
  本来不谈固件，就不出这两张卡。
- **没给固件时的中性提示**：`firmware_scanned is None and conflicts_given` 时，
  alert 下面加一条 `.note`：「这一页没有接固件：冲突一栏未核对，不能当成
  「没有冲突」。」比红字轻，但不能不说。
- **check 侧同口径**：`check` 扫到 0 个宏时页面已经写出去了（退出 1 在后），
  所以 `--html` 传 `firmware_scanned=True if scan.pins else False` 并附 note；
  终端那行「扫了 N 个引脚宏，发现 M 条差异」在 N=0 时改成「扫到 0 个引脚宏，
  这次一条差异都没比对」；`--markdown` 首行写「扫描宏 0 个：固件侧没有核对，
  下面不能当成「没有差异」」，不再印错误 0 / 警告 0。

四种状态现在长得各不相同：扫了且干净（数字 0，绿）/ 扫了有错（数字 N，红）/
给了固件没扫成（红字 alert + 未核对）/ 没给固件（中性 note + 未核对）。

测试 299 → 307（+8：markdown 三态两条加对照组、看板三态两条加对照组、
check 空宏的终端 / markdown / 看板各一条）。

## 评审两条收口（v0.5.2 修）

上一轮说 impact 假绿已修，其实只修到"路径不存在"。同一个洞还有另一半：

- **空目录也算扫失败（v0.5.2）**：`--firmware` 指到一个真目录、里面只有注释没有宏时，
  `scan_firmware` 返回 `ok=True, pins=[]`，于是走"扫成功"分支，退出码 0、正文还写
  「改版没有引入新的固件冲突」——而同样输入 `check` 已经退出 1 了。现在 impact 补一条
  空判定：`scanned.ok and not scanned.pins` 时追加 `FIRMWARE_NO_PINS` 问题，
  与 `check` 同一个口径退出 1。报告正文、逐条影响说明、HTML 看板三处措辞同步：
  扫失败时不再出现「无需改动」，改成「固件侧没核对，这条变更影响哪些宏还不知道」。
  退出码只有三档：0（扫了且干净，或没给固件只比图侧）/ 1（给了固件但没扫成，结论不可信）
  / 2（扫了且真有冲突）。呈现层（终端 / JSON / markdown / HTML）另按四种长相区分，
  见上面「展示层三态收口（v0.5.3）」「单一数据源收口（v0.5.4）」「组合场景口径（v0.5.5）」三节——
  那四张脸只影响怎么写，不改退出码。
- **测试块位置（v0.5.2）**：`tests/test_p0_features.py` 与 `tests/test_p1_features.py`
  里新增的测试类写在 `unittest.main()` 后面，`discover` 模式不受影响，但直接
  `python tests/xxx.py` 会少跑 9 条。已把 main 块统一挪到文件末尾。

测试 296 → 299（+3：空扫与 check 同口径、空扫 markdown 不写「无需改动」、空扫看板出红字）。

## 第十五轮评审加固（已发版 v0.3.13，commit 1f0b241）

第十四轮把探针座并进调试器表，但只收了 TC2050 一个型号。TC2030 / TC2070 是同一家
（Tag-Connect）的另外两款弹簧针座，型号按针距和针数排，逐型号往正则里写列不完：
TC2030-STM32、TC2030-CTX-STM32、TC2070-STM32 与真 STM32 同板时仍多认一个主控。

- 型号改家族前缀：`tc[_-]?2050` → `\btc[_-]?20\d0\b`。TC20x0 是这一系列的型号
  形状（TC2010/TC2030/TC2050/TC2070），中间四位固定、末位是数字，按前缀匹配
  才不会被下一个型号再打一次。带字母的 TC20X0 不是型号，不在家族里 —— 边界留在
  正则的 `\d` 上，不额外放宽。
- 矩阵扩到 17 行探针座：TC2050 / TC2030 / TC2070 各三种写法（裸型号、-STM32、
  -ARM20 / -CTX-STM32 / -XK）加 Tag-Connect、SWD 排线。
- 新增 `test_tc20xx_family_matched_by_prefix`：用没进表的两款（TC2010 / TC2090）
  验证家族前缀真的在起作用。哪天有人把正则改回逐型号硬编码，这条会先红。
- 测试 222 → 223（矩阵 11 条，177 组 subTest）。

## 第十四轮评审加固（已发版 v0.3.12，commit 8528d5d）

第十三轮挡住 link/dap 一类调试器，但探针座这一支漏了：TC2050、Tag-Connect 是
「焊盘 → 弹簧针 → 排线」的转接件，名字照样能写成 TC2050-STM32、Tag-Connect-STM32，
而这两个词都不在调试器表里；part + TC2050 + 数字脚名时强词直接放行，与真 STM32
同板抢 SWDIO/SWCLK，报 2 条 MULTI、exit 2。纯 TC2050 和 SWD-10 反而正常 —— 名字里
连强词都没有，走的是名称连接器词那条路。

- 探针座并入调试器表：`_DEBUGGER_NAME_RE` 补 tc2050 / tag-connect / swd / cmsis /
  jtag-swd / icdi / cti / cortex-debug。它们和调试器同性质（整板引排针、不是芯片），
  判据也一样：一个 IO 语义脚名都没有才否，脚名是 IO0/PA5 时仍是主控。
- 矩阵扩容：`tests/test_controller_matrix.py` 新增 PROBES 表（9 种探针座），进非主控行
  （封装给 DIP-10 而非连接器系列，第 1 级封装否决不生效，考的就是名字判据本身）；
  加两组用例（探针座带 IO 脚仍判是、探针座与真 MCU 同板不报 MULTI）。
- 矩阵口径勘误：上一版写的「164 组 subTest」是整套 220 测试的 subTest 总数，不是矩阵
  自己的行数。按当时代码实测：第十二轮 5 test / 66 subTest，第十三轮 8 test / 115
  subTest，本轮 10 test / 154 subTest。文档按实测数回写。
- 测试 220 → 222（矩阵 10 条，154 组 subTest）。

## 第十三轮评审加固（已发版 v0.3.11，commit 7c92772）

第十二轮挡住开发板（名字含 board/kit/dk），但调试器这一类漏了：ST-Link、CMSIS-DAP、
J-Link、DAPLink、ULINK、PICkit 这些名字里带 STM32/CMSIS 强词，又不含 board/kit，
part + XH + 数字脚名时被强词直接放行，与真 STM32 同板报 2 条 MULTI。

- 调试器硬否：新增 `_DEBUGGER_NAME_RE`（st-link / j-link / cmsis-dap / dap / daplink /
  ulink / pickit / esp-prog / wch-link / openocd / jtagice / probe / debugger /
  programmer），排在硬证据 A/B 之后、强词之前，一个 IO 语义脚名都没有就否。
  名字里的 STM32/CMSIS 是它「伺候谁」，不是它自己是谁。
- 连接器封装补 XH 系列：`_CONNECTOR_FOOTPRINT_RE` 加 `\bxh\b|\bph\d|\bzh\d|\bght\b|molex|dupont`。
  XH 是 JST 线对板连接器，不是芯片封装，第 1 级反向证据就会否；这对调试器/开发板
  那些「part + XH」的排针马甲是决定性的一刀。
- 矩阵扩容：`tests/test_controller_matrix.py` 加 DEBUGGERS 表（10 种调试器）进非主控行，
  加三组用例（调试器带 IO 脚仍判是、XH 封装先于名字否决、调试器与真 MCU 同板不报 MULTI）。
- 测试 217 → 220（矩阵 8 条，115 组 subTest）。

## 第十二轮评审加固（已提交 da8c9d1，发版 v0.3.10）

第十一轮把判定顺序换对了，但缺硬证据时还有缝：开发板排针（整块板引到排针，
脚名是序号）在 componentType=part、封装写成 XH、名字是 nRF52-DK / ESP32-DevKitC /
Pico 这类整板型号时，三条反向证据全落空，只能靠名字里的家族强词判——于是被判主控。

- 开发板硬否：新增 `_DEV_BOARD_NAME_RE`，名字命中整板型号（dk / devkit / nucleo /
  discovery / launchpad / evb / board / kit / pico / arduino / micro:bit / beagle /
  raspberry / jetson / teensy）且一个 IO 语义脚名都没有 → 否。
- 判据位置：排在硬证据 A/B 之后、强词之前。所以「开发板名字 + IO 脚名」的板上芯片
  仍判主控（ESP32-S3-WROOM 这类模块脚名是 IO0…，不受影响），只有整板引排针才否。
- 回归表合并：新建 `tests/test_controller_matrix.py`，把第 1–5 轮散落在
  test_pincontract.py / test_robustness.py / test_review_round2.py 里的主控用例抽成
  纯判定表（真 MCU 15 行、非主控 24 行、开发板 9 种 ×3 组），再加一条夹具文件级
  集成（6 个 case*.json 的主控名单）。加上第十轮的 test_round10_regression.py，
  现在 1–12 轮场景全在一处，动 is_mcu 两张表都要过。
- 测试 212 → 217（矩阵 5 条，含 66 组 subTest）。

## 第十一轮评审加固（已提交 6c3d27f，发版 v0.3.9）

第十轮还在词表里打补丁，这轮换判据顺序：硬证据先行，名称词只做辅助。

- 强词压过连接器特征：STM32-JTAG-14、STM32-SWD-20 这类排针名字带具体型号强词，
  纯数字脚名 + 调试词本来是排针特征，却被强词直接放行。现在强词命中后还要过一道
  「io_like==0 且 ≤20 脚且名字像连接器」的检查，排针不再翻案；真芯片靠 IO 命名脚进来。
- 占位符的 20 脚门槛拆了：case5 的 12 脚 STM32 占位符、8 脚 SOP-8 ATtiny 占位符
  都曾 NO_CONTROLLER。现在只要 IO 命名脚 ≥4 且占一半以上就认主控（硬证据 A），
  不再看脚数下限；纯数字脚名的占位符仍不认。
- 回归修好：U1 名含 jtag 的真 MCU（MSP430-JTAG-MCU / ATmega-JTAG-MCU / ESP32-JTAG-Debug）
  第十轮被名称词误杀，现在由 IO 脚名这条硬证据保住。
- 判据顺序固定为七级：连接器反向证据 → 排针/占位符名字硬否 → IO 脚名占多数（硬证据 A）
  → 真实封装 + ≥20 脚 + 有 IO（硬证据 B）→ 强词（排针特征可翻否）→ 名称连接器词 → 弱词兜底。
- 回归表扩容：tests/test_round10_regression.py 加 4 组第十一轮用例（排针强词、
  小脚数占位符、真 MCU 带 jtag 名、排针名硬否），全表 11 组。测试 208 → 212。

## 第十轮评审加固（已提交，发版 v0.3.8）

改了三轮还在打地鼠，这轮收口：名称词分级 + 占位符放宽 + 全量回归表固化。

- 家族词优先让 MSP430-JTAG-14 翻案：裸 "msp430" 是强词，排针名字里就带它，
  缺硬证据时（位号 U/P、封装普通）被认主控，与真 MSP430 同板报 5 条 MULTI / exit 2。
  把词表拆两级——强词只放具体型号（esp32/stm32/attiny/atmega/msp430g/f/e/picXX），
  裸 msp430/avr/pic/mcu/soc 降为弱词只做辅助。MSP430-JTAG-14 没 msp430g/f/e 强词，
  落到 jtag 辅助词被正确否；MSP430F5529 这类真芯片照认。
- 弱词接进兜底：通用词配合真实封装 + ≥8 脚也能认主控，但单独不算数，避免排针混进来。
- 占位符误杀：={Manufacturer Part} 这类未解析名 + LQFP-48 + 28 脚的 STM32 原来
  被身份门槛判非主控、NO_CONTROLLER（--controller 能绕过）。放宽为「占位符 + 真实 IC
  封装（非排针/测试点）+ ≥20 脚」即认主控；纯数字脚名无封装的占位符仍不认。
- 全量回归：新建 tests/test_round10_regression.py，把第六到十轮所有主控/连接器场景
  固化成一张表（小脚数 MCU、AVR、连接器硬证据、辅助词、JTAG 排针、占位符、--controller），
  以后动 is_mcu 先跑这里。测试 201 → 208（7 条，含多组 subTest）。
- 保真：第八/九轮的 probe 全部不退化，MSP430-JTAG-14/GPIO-Breakout-6 仍非主控，
  PIC10F200/ESP32-JTAG-Debug/ATmega 仍主控。

## 第九轮评审加固（已提交 5b991ba，发版 v0.3.7）

第八轮的排除规则矫枉过正：名称/封装/位号前缀里带 jtag、Socket、P 就一律否，
把真 MCU 也杀了；--controller 显式指定同样失效。改成「类型为主、名称为辅、
家族词优先、--controller 无条件信任」：

- 反向误伤修好：ESP32-JTAG-Debug（家族词 esp32 优先于辅助词 jtag）、
  ATmega328P 的 DIP-28_Socket 封装、P1 前缀的 PIC10F200 都恢复 is_mcu=True。
  家族词优先于名称里的 jtag/debug 辅助词，位号前缀去掉 P，Socket 不再单独否 IC。
- 漏网排针堵住：X1(part)、U2(GPIO-6) 靠名称辅助词与身份门槛排除；
  XH-6 的 JST 封装仍排除。脚名兜底要求器件有身份信息，纯 GP0 占位符不再认主控。
- --controller 强制入口：显式指定的位号即使 is_mcu=False 也无条件纳入契约，
  报 CONTROLLER_FORCED/info，不再 NO_CONTROLLER/exit 2。
- 第八轮目标不退化：MSP430-JTAG-14 与 GPIO-Breakout-6 仍判非主控、不误报 MULTI。
- 回归测试 197 → 201（ControllerPriorityRound9Test 4）；
  当时口径 201 tests / 89% / ruff / demo 全绿（第十轮起 208）。

## 第八轮评审加固（已提交 4aad8a4，发版 v0.3.6）

根因：靠堆关键词认主控的路走到头了——每加一个家族词（avr → msp430 → GPn）
就会误伤一批名字里带同样词的连接器。改成反向证据优先：先用位号前缀 /
componentType / 封装 / 名称把连接器、排针、烧录座排除，再做名称匹配。

- msp430 裸子串命中标准 14 脚烧录排针 MSP430-JTAG-14（J8）：与真 MSP430 板
  共存时 J8 被当主控，TCK/TMS/TDI/TDO/RST 五条网络报 MULTI_CONTROLLER_PIN_ON_NET、
  exit 2。加 _is_connector_like 后 J8 排除，MULTI=0，controllers 只剩 U1。
- GPn 脚名线索把 6 脚 GPIO-Breakout-6 排针判成主控，GND 2→3 误报
  PCB_PIN_SWAPPED：同样被连接器排除拦下，降 PCB_PAD_NUMBER_DIFFERS / info。
- 一处修好三处受益：contract / pcbcheck / cli --list-controllers 共用 is_mcu。
  保真核验：PIC10F200、MSP430G2231 仍是主控，真实快照 ESP32-S3 未被误排。
- 回归测试 194 → 197（ConnectorExclusionTest 3）；
  当时口径 197 tests / 89% / ruff / demo 全绿（第九轮起 201）。

## 第七轮评审加固（已提交 36d91ec，发版 v0.3.5）

上一轮给 is_mcu 加的 "avr" 裸词按子串匹配太宽，把 6 脚烧录排针 AVR-ISP-6（J3）
当成主控，GND 2→3 报 PCB_PIN_SWAPPED / error、exit 2——上一版还是 False，属小回归。
同时词表漏了小脚数 / 非通用命名的 MCU，真交换只报 info，单颗还会 NO_CONTROLLER。

- avr 裸词收窄：去掉 "avr"，只留 attiny/atmega；补精确家族号 msp430 与
  pic10/pic12/pic16/pic18/pic24/pic32，不用裸 "pic"，避免同类误伤。
- GPIO 脚名线索：_GPIO_NAME_RE 与 is_mcu 的 io_like 补上 GPn（Microchip PIC）
  和 Pn.m（TI MSP430，原来只认 Pn.mm 两位）。不加的话 PIC10F200 / MSP430G2231
  这类小脚数 MCU 真换脚只报 info，单颗还会 NO_CONTROLLER / gen exit 2。
- 实测：AVR-ISP-6 排针降 PCB_PAD_NUMBER_DIFFERS / info、is_mcu=False；
  PIC10F200 与 MSP430G2231 真交换报 PCB_PIN_SWAPPED / error、is_mcu=True。
- 回归测试 191 → 194（ControllerRolePrecisionTest 3）；
  当时口径 194 tests / 89% / ruff / demo 全绿（第八轮起 197）。

## 第六轮评审加固（已提交 04d4cc6，发版 v0.3.4）

中高优先级：主控判定不能按脚数阈值猜。根因是 pcbcheck 的 _controller_like 只看
「脚数 ≥ 20」，与契约用的 roles.is_mcu（名称/封装线索 + IO 脚名）不等价：

- 漏报：8 脚 ATtiny85 的 LED_A/LED_B 真交换，只报 info / exit 0。
- 误报：20 脚排针 J2 的 GND 从 2 改 3，当成主控换脚报 error；同情况脚数不到 20 又不报，结论取决于阈值。

修法：roles.is_mcu 补上 ATtiny/ATmega/AVR 家族词，加「IO 命名脚 ≥ 4 且占多数」这条小脚数线索；
pcbcheck 直接 import 并复用 is_mcu，主控清单与契约、--list-controllers 同一判据。
实测：ATtiny85 真交换报 PCB_PIN_SWAPPED/error，J2 数值焊盘差异降 PCB_PAD_NUMBER_DIFFERS/info。

- pcb.available: null：pcb 块在手但可用标志拿不到，原来静默跳过对账。现在和布尔
  false / 字符串 "false" 一样按抓失败，报 PCB_CAPTURE_FAILED/error，CI 不再分不清「没启用」和「抓失败」。
- 回归测试 188 → 191（ControllerRoleTest 2 / PcbNullFlagTest 1）；
  当时口径 191 tests / 89% / ruff / demo 全绿（第七轮起 194）。

## 第五轮评审加固（已提交 700eaff，发版 v0.3.3）

第四轮收口后核对出三条，前两条会产生错误结论，第三条是公开仓库仍泄漏：

- 带前缀的简写宏消歧方向反了：LED_CTRL/LED_STATUS 并存时，`BOARD_LED 7`（脚号正确）
  反报 MACRO_MISSING_FOR_NET / exit 2，`BOARD_LED 4`（旧脚）却 exit 0。根因是拿完整宏名
  `BOARD_LED` 去匹配网络 `LED_CTRL`，没剥 --prefix 与位号前缀。加 `_bare_macro_name`
  先剥前缀再做前缀消歧：脚号对 exit 0、旧脚报 PIN_NUMBER_MISMATCH / exit 2。
- 数值自定义焊盘误判换脚：desig_aligned 的「共有网络全部对齐」里，后一个网络匹配会把
  前一个的 False 覆盖回 True；J1 数值焊盘 2↔3 仍报 PCB_PIN_SWAPPED / error。改成遇不一致
  立即锁 False；再按 roles.is_mcu 同一判据（脚数 ≥ 20）区分主控与传感器/连接器：
  主控脚集合变化是真换脚仍报 error，传感器数值焊盘差异降到 PCB_PAD_NUMBER_DIFFERS / info。
- PII 文字泄漏（阻断项）：图片虽已涂黑，但 git 历史里 28 个提交的 docs/SIGNUP.md 仍含
  真实姓名与手机号，`git show d968336:docs/SIGNUP.md` 可读。当前文件改成「已填（不落盘）」
  不够，公开仓库按已泄漏处理。用 git filter-repo 的 blob callback 按字节重写全部 60 个
  commit：手机号、姓名都替换成「已填（不落盘）」/「[已脱敏]」。全历史 `git log -S` 与
  `git grep` 已为空。坑：姓名末字是「洪」U+6D2A，不是「海」U+6D77；callback 用 chr()
  构造汉字避开 PowerShell 多行中文吞码。
- 回归测试 185 → 188：新增 PrefixedMacroAmbiguityTest（2）/ NumericCustomPadTest（1）；
  当时口径 188 tests / 89% / ruff / demo 全绿（第六轮起 191）。

## 第四轮评审加固（已提交 13705d2，发版 v0.3.2）

第三轮收口后又核对出 5 条，三条会产生错误结论的代码问题先复现再修，PII 历史泄漏作为发版阻断项单独处理：

- 前缀别名歧义：LED_CTRL 与 LED_STATUS 同在时，`#define LED 7`（脚号正确）原来报 MACRO_MISSING_FOR_NET / exit 2，
  `#define LED 4`（旧脚）反而 exit 0。给 check 加「脚号消歧」：宏名前缀多命中时，用固件脚号在原理图
  实际挂的网络定意图；脚号也对不上时取前缀命中的一个网络继续逐宏核对。现在脚号对 exit 0、旧脚报
  PIN_NUMBER_MISMATCH / exit 2。
- 自定义焊盘误判：J1 的 VCC 用 1（恰好等于脚号）、GND 用 A1（原理图写 2）原来报 PCB_PIN_SWAPPED / error。
  desig_aligned 从「任一网络对上就整颗放行」改为「共有网络全部对上才算对齐」，混合编号降到
  PCB_PAD_NUMBER_DIFFERS / info。
- pcb.available 字符串 false：字符串 "false" 原来当真值，冒出 13 条假 PCB_NET_MISSING_IN_BOARD / exit 2。
  用 _as_flag 归一化，字符串 false 按抓失败报 PCB_CAPTURE_FAILED / error。
- NEXT.md 历史测试数：上一轮全库替换把「第二轮 174 / 第一轮 157」也改成了 185，已按当时实测数 174 / 157 与覆盖率 88.05% / 88.75% 回写。
- PII 历史泄漏：git 历史旧 blob（74a25a3 及更早）仍能 OCR 出姓名与手机号，公开仓库等于已泄漏。
  已用 git filter-repo 按内容 SHA1 重写全部 58 个 commit，旧 blob 14debf83… 从所有历史与 tag 中消失，
  只剩涂黑版 98aaddcd…；工作区与远端历史都要 force push 对齐。姓名与手机号按已泄露处理，不再当作私密信息。

当前代码修复验证：unittest / pytest / ruff / demo 全绿，测试数见下方当前口径。

## 第三轮评审加固（已提交 f349554）

上一轮的两条「部分修复」加四条新发现，全部按「先复现、再改、再回归」收口。测试 174 → 181：

- 宏校验方向错位：case2 的 LED_CTRL 在 U1.7，固件简写宏 `#define LED 4` 原来是 exit 0 只 INFO，
  脚号本来对的全名宏反而报 error。给 `_match_net` 加唯一前缀简写匹配（LED → LED_CTRL，
  多命中不猜），pad 索引带上网络防止拿悬空脚焊盘号当脚名。现在真漂移报 error，写对的不误报。
- 同 primitiveId 分段导出整条丢：两条 U1（1–4 脚 / 5,8,9 脚）原来丢掉第二条，
  BUTTON/I2C 网络全没。改成按脚号合并进同一个器件，冲突脚单记；契约发
  DUPLICATE_COMPONENT_MERGED（无冲突 warn、有冲突 error）。不同 primitiveId 仍按重号报错。
- 散热盘误判：GND 多一个 U1.32（EP 散热盘）原来报 PCB_PIN_SWAPPED / error。
  换脚判定加「脚数相同」条件，板侧多/少焊盘落回 PCB_PAD_NUMBER_DIFFERS / info。
- PCB 抓取失败静默：`--with-pcb` 抓失败（pcb.available=false）原来 exit 0 无 issue，
  CI 分不清「没启用」和「抓失败」。现在抓失败报 PCB_CAPTURE_FAILED / error 并给修复建议；
  pcb 块整个不存在才安静跳过。

全套 181 passed、26 subtests，覆盖率 88.33%，ruff E9,F 全过，demo.py 四幕真绿。

## 第二轮评审加固（已提交 cb7cc88）

评审又核对出一批更隐蔽的「假装成功」路径，本轮全部修完，共 17 条新回归用例，测试总数 174：

- fix 写坏宏 / 吞注释：STM32 的 PA5 在物理脚 2，旧 fix 拿 2 改固件会写坏。
  给 Conflict 加 expected 字段，fix 只认 lint 给出的应写固件脚名，不再拿物理脚号兜底；
  非数字脚名退成字符串字面量。行尾 // 注释整段原样保留。
- PCB 假绿：同主控换脚但位号集合不变时只报 info、exit 0。新增 desig_aligned 预扫描，
  焊盘号口径本就对齐的位号再出现脚集合变化，报 PCB_PIN_SWAPPED / error。
- PII 泄漏：signup-form.png 里真实姓名、手机号、群二维码全部涂黑，引用路径不变。
- 外部 EN 误判：IO4 接稳压器 EN 被判 LOCKED。保留网络拆两类：UART/USB/SWD 这类芯片
  固定外设无视脚名照锁；EN/BOOT 这类外部使能，脚名是通用 IO 时放行。
- 重复位号：同 primitiveId 副本记入 dropped 并去重，不同 primitiveId 仍报错。
- schdiff 漏报器件替换：位号没变但名字/封装/供应商号变了，原来报完全一致，新增 COMP_REPLACED。
- 改名宏漏检：宏名对不上任何网络却又指向一条有信号的脚，原来只降 warn，
  新增 MACRO_MISSING_FOR_NET / error。
- 坏输入抛栈：规则表顶层数组、-o 指向目录、degree 非数字、netlistAvailable 为字符串 false、
  目录里一个空 c 文件、render/explain 坏 JSON，全部改成友好提示 + 退出码 1，不再甩 traceback。
- demo 硬编码成功：第二幕结论写死 True，改成用真跑的退出码与冲突码判定。
- render 支持 hal：CAPABILITY 说 render 能出 hal 但 choices 没有，补上。
- capture 两个 bug：gate 的 needle 带空格永不命中（窗口没连上也过闸），改成去空白后比；
  extract_json 会被日志里先出现的对象抢先，改成优先挑含 result/components/nets 的对象。

全套 174 passed，覆盖率 88.05%，ruff E9,F 全过，demo.py 四幕真绿。新增用例在 tests/test_review_round2.py。
## 按评审清单加固（main = e215f41）

外部评审提了 14 条问题，逐条修完，测试 157 条全绿，CI 从「看起来绿」改成「错了就红」。
主线一句话：这个工具的价值全在报告可信，所以先修会假装成功的路径。

- check 不再假装成功：固件路径不存在 / 空文件 / 二进制 / 一个宏都没扫到，一律 exit 1；
  契约自身的 error（如 NO_CONTROLLER）进报告与退出码；新增 `--strict` 把 warn 也纳入。
- 解析补齐真实写法：行注释与块注释先剥离（含跨行、含 URL 里的 `//`）；
  `GPIO4` / `GPIO_NUM_4` / `(gpio_num_t)4` / `4u` / `0x1F` / `PA5` / `P1.02` / `IO4` / `"PA5"`
  全部归一化；三位脚号与 nRF 点号不再漏报。
- 写回不再毁工程：从整文件重写改成按行替换，编码与 BOM 从原文件探测，
  换行逐行保留，行号漂移跳过并报出来；dry-run 有待改项返回 3，apply 后仍有差异返回 2。
- 规则自洽：家族别名归一化（`ESP32-S3-WROOM-1-N8R8` 能命中 espressif / esp32s3-n8r8），
  宽家族遇更具体型号让位；保留脚表按真实型号拆开（S3 strap 锁 IO0/3/45/46，N8R8 另锁 IO26–32）；
  规则表当场编译每条正则，坏规则报出 id 与字段。
- 打包：新增 `pyproject.toml` + console script，`pip install -e .` 后任意目录可跑，
  内置规则随包发布，不再依赖当前工作目录。
- CI：去掉 `if [ -f snapshot.json ]` 跳过写法，e2e 五步全部 fail-closed；
  新增 ruff lint job；矩阵扩到 ubuntu/windows × 3.10–3.13；覆盖率门禁 85%（当前 88.75%）。

新增回归用例在 `tests/test_robustness.py`（33 条）与 `tests/test_ingest_edges.py`（29 条），
每条对应评审里的一项。文档口径（版本 0.24.0 / 当前测试数 708 / 覆盖率 87%（4807 语句漏 639）/ 成片 17 幕 3 分 50 秒）已统一；上文各历史段落保留当时实测数。

## 视频已重录并上线（当时 main = 2373b39，CI 两条 success）

`demo/video/pincontract-demo.mp4` = 5,366,130 字节，时长 192.25s，4614 帧，15 幕。
上一版是 4,822,423 字节 / 12 幕，本版的两幕接了真实 EDA 工程：

- 第一幕「链路检查」：真实 `pincontract capture --health` 输出，health JSON 里有
  windowId `eed65074-e4e4-4337-9e22-2534e712cc49`、connectorVersion 1.24.0、
  projectUuid `30762746531dadbc8934fb79869538efbc418594d5eab9a4f266f6d045c1448e`，退出码 0。
- 第二幕「抓快照」：走官方 `sch read`，拿到 22 个器件 / 8 个网络，
  写出 `out/snapshot.json` 与 `out/board_pins.h`（104 行），退出码 0。

线上已同步：Pages 直链 HEAD 返回 200 / video/mp4 / Content-Length 5366130，
Release v0.1.0 的 `pincontract-demo.mp4` 附件也是 5,366,130 字节。

## 这次踩到的两个坑（下次别重犯）

### 1. 点 EDA 顶栏菜单必须 DPI 感知

窗口 device-scale-factor 是 1.75。PowerShell 没做 DPI 感知时 `SetCursorPos`
的坐标会被系统再缩放一次，落点全偏，表现是「点了没反应、截图像素字节数一直等于基线」。

解法：脚本开头先 DPI 感知，再点。

```powershell
Add-Type -TypeDefinition 'using System;using System.Runtime.InteropServices;public class D{[DllImport("user32.dll")]public static extern bool SetProcessDpiAwarenessContext(IntPtr v);}'
[D]::SetProcessDpiAwarenessContext([IntPtr]::new(-4)) | Out-Null
```

有效坐标（窗口 rect -8,-8）：EDA Agent = (873,16)，弹出的 Reconnect = (897,80)。
现成脚本 `D:\tmp\ee\clickdpi.ps1`，读环境变量 `CLICK_X` / `CLICK_Y`。

### 2. `sch read` 前必须先激活原理图页

不激活直接读会报：

```
EDA_CALL_FAILED: Failed to read schematic components.
detail: 获取所有器件失败。请先调用 dmt_EditorControl.openDocument(<原理图图页 uuid>) 激活目标图页
```

```powershell
easyeda doc ls --project pincontract-demo          # pcb PCB1 / schematic P1 aa947935cee9d394
easyeda doc switch "P1" --project pincontract-demo # ✓ switched to schematic "P1"
python -m pincontract capture --project pincontract-demo --header board_pins.h
```

## 完整重录流程（要再录一遍时照这个走）

1. 开 EDA：`D:\tmp\ee\open-demo.ps1`（已指向 pincontract-demo 工程），等标题出现工程名
2. `D:\tmp\ee\shot.ps1` 截图确认窗口在
3. `$env:CLICK_X=873; $env:CLICK_Y=16; D:\tmp\ee\clickdpi.ps1` 开 EDA Agent 菜单
4. `$env:CLICK_X=897; $env:CLICK_Y=80; D:\tmp\ee\clickdpi.ps1` 点 Reconnect
5. `easyeda health` 确认 `windows` 数组非空
6. `python -m pincontract capture --health` 五项全 ok
7. `easyeda doc switch "P1" --project pincontract-demo`
8. `Remove-Item -Recurse -Force demo/video/voice`（清了才会重念）
9. `python -X utf8 tools\make_demo_video.py demo/video/pincontract-demo.mp4`（约 2 分钟）
10. 抽帧核验：`ffmpeg -ss 30/42/95/108/130/155 -i <mp4> -frames:v 1 <png>`
11. `git add -f demo/video/pincontract-demo.mp4`（`.gitignore` 挡着，必须 -f）
12. `gh release upload v0.1.0 demo\video\pincontract-demo.mp4 --clobber`
13. Pages 自动重建，等 1 分钟 HEAD 核对 Content-Length

## 环境备忘

- daemon 昨夜会死。`easyeda daemon start` 是前台阻塞的，`ops_bash` 直接跑会 120s 超时，
  必须走后台 job。daemon 没有 `status` 子命令，只能打 `/health`。
- daemon 端口 60832，日志在用户目录下 `.easyeda-agent/daemon.log`。
- 生成物 `board_pins.h` / `snapshot.json` / `contract.json` 会落在仓库根，录完记得清掉。

## 审计修复：必修 1-5 + 建议修 6-13（2026-12-12，v0.11.0）

一轮全库审计抓出 5 个真 bug 和一批能力缺口，分两个 commit 落地。

### 必修（真 bug，行为变化）

- **假绿封死**：多页合并时任一页 `netlistAvailable` 不是 true，合并快照 `netlist_ok=False`
  并记原因，摄取抛 `NETLIST_MUTED`；单页口径一致。以前字符串 'false' 会被当真值放过去。
- **跨页器件并脚**：同名器件跨页脚号取并集；同号不同内容记 `mergeConflicts`（先见为准）；
  两个 `primitiveId` 对不上直接报错退出。以前后页直接覆盖前页，丢脚不吭声。
- **基线自吞**：`--baseline` 指向不存在的文件不再回退成「刚写出的结果」，直接退出码 1，
  提示怎么初始化基线。
- **回环误报**：`NET_SHARED_BY_CONTROLLERS` 按「不同主控数」判，同一主控自己的回环不再报
  error（契约侧 `SAME_CONTROLLER_LOOPBACK` warn 保留，两边不再矛盾）。
- **家族误锁**：IO19/IO20 的 USB 规则只锁 ESP32-S3/S2，老 ESP32-WROOM-32 不再误伤。

### 建议修 6-13（能力补齐）

- **STM32 HAL 能回流自验**：`GPIOx_PORT` + `GPIO_PIN_n` 配对归一（单边不成对不动，防假错）；
  include 头按型号推断（F1/F4/G/H/L/W），`--hal-include` 可覆盖。
- **`--prefix` 校验**：数字开头、带连字符这类非法前缀在 argparse 拦下（退出码 2）。
- **主控 0 脚**：新增 `CONTROLLER_WITHOUT_PINS` error，不再生成 25 行空头文件还报成功。
- **扫描扩围**：`.ino/.cxx/.hxx/.hh/.cc` 进固件扫描（与 watch 共享 `SOURCE_SUFFIXES`）；
  认不出的宏全部记 note（限流 40 条，超出给汇总数），不再静默跳过。
- **空闲脚告警**：固件宏落在空闲脚上给 `FIRMWARE_PIN_ON_SPARE` warn（以前静默）。
- **capture 堵漏**：`--out` 指目录直接退出；读图页失败输出为空有守卫；网表静音且一个
  输出物都没要时退出码 1；PCB 网表拆 `result` 包，被包裹时不再误判「板是空的」。
- **小修**：`history` 的字符串 'false' 正确显示 no；Markdown 表格竖线转义；banner 注释
  转义；`_print_controllers` 无主控退出码 3→0（让位给 fix dry-run）。
- **规则表**：加 `msp430-p` / `pic-gp` 两个家族（`P1.0` / `GP5` 固件写法透传），家族 5→7。
- **诊断码 41→44**：新增 `CONTROLLER_WITHOUT_PINS` / `FIRMWARE_NO_PINS` / `FIRMWARE_PIN_ON_SPARE`。
  （本轮之后又加到 45，见下节。）
- action.yml `install-ref` 默认钉 v0.10.1。

### 测试与遗留

- 全量 463 条全绿（skipped=4）；覆盖率 85.95%（pytest --cov，3802 语句漏 534）。
- 遗留（已由下一轮解决）：DTS / zephyr overlay 的属性写法（`&gpio0 13` 这类）当时不支持——扫描器是 C-only。

## PCB 对账第二轮：机械焊盘降级 + PCB 文档自动发现（2026-12-12，v0.11.1）

上一轮把三层校验打通后，真机上最常撞的两件事：板上安装孔被铜皮挂到 GND 就报 error，
以及 `--with-pcb` 非要人肉给 `--pcb-doc`。

### 机械焊盘不算连接差异

- 位号 `MH1` / `MP2` / `NP3`（安装孔、无网络脚挂电源平面）用正则
  `^(MH|MP|NP)\d+$` 识别，大小写不敏感。
- 纯机械差异给新码 `PCB_EXTRA_MECHANICAL_PAD`（info），不卡 CI。
- 与真差异（缺脚/多脚）混在一起时，error 只按真实成员报，机械焊盘在消息尾附注
  「另有机械焊盘 MH1.1，不算差异」，不会混进「板上多」那一串。
- 原理图侧有、板上没有的机械脚**仍是 error**：板上孔没连平面是真发现，不能放过。
- 没有点的裸位号（`MH1`）不参与对账，匹配器直接放过。

### PCB 文档自动发现

- 新增 `capture.list_pcb_docs()`：从 `doc ls` 取 PCB 行（行格式 `type name uuid`，
  `★` 是当前激活标记，位置不固定）。
- `--with-pcb` 不给 `--pcb-doc` 时自动取第一个 PCB 文档；多个时 stderr 提示用
  `--pcb-doc` 指定，单个时 stdout 打印「自动发现 PCB 文档 X」。
- 真机未验的假设：PCB 行首 token 按 `startswith("pcb")` 匹配，官方若改叫
  `pcb_doc` 也仍命中。

### 测试与文档

- 新增 `tests/test_round13_pcb.py`（11 条）：纯机械 info / MP·NP 前缀 / 混合差异只报真实成员 /
  原理图侧机械脚仍 error / 匹配器边界 / `doc ls` 解析（★ 行、失败返空、`--project` 透传）/
  新码可查 / 码表 45 条。
- 全量 463 条全绿（skipped=4）。
- `docs/ERRORS.md` 按 45 条重生成；README 码数与测试数同步。

## 固件侧设备树回流（2026-12-12，v0.12.0）

上一轮遗留的 DTS 缺口补上了：Zephyr 工程把引脚写在 `.dts` / `.dtsi` / `.overlay` 里，
以前扫描器是 C-only，整份设备树被当成「没有宏」直接跳过。

### 认哪些写法

- 后缀扩到 `.dts` / `.dtsi` / `.overlay`（`DTS_SUFFIXES`），`_iter_files` 与 `watch` 共用 `SCAN_SUFFIXES`。
- 只认**性质名里带 `gpio`** 的赋值：`cs-gpios = <&gpio0 13 GPIO_ACTIVE_HIGH>`、`gpios = <&gpioa 5 0>`。
  中断（`interrupts`）、时钟（`clocks`）、DMA（`dmas`）里的 `<...>` 不当引脚。
- 控制器归一：`gpio0` → 裸编号 `13`，`gpioa` → `PA5`；`gpio` 后面既不是 0-9 也不是 a-k 的形态，
  记 note 承认认不出，不猜。
- 宏名靠节点栈补上下文：节点 label 优先，没有 label 用性质名；同一节点多个 gpio 性质时
  加性质名后缀防撞名。

### 为什么 dts 只做脚位校验

设备树没有「宏名 = 网络名」这个约定（宏名来自节点标签，`led_ctrl: led { gpios = ... }` 里
网络名根本不出现），所以对 dts 引脚不做宏名比对，只校验三件事：脚在不在原理图
（`PIN_NOT_IN_SCHEMATIC`，消息带「（设备树）」）、是不是空闲脚（`FIRMWARE_PIN_ON_SPARE`）、
是不是锁定功能脚（`FIRMWARE_PIN_ON_RESERVED`）。

同时在 `covered_nets` 预扫里把 dts 引脚所在网络算作已认领，否则同一条网络会既被 dts 认领
又报一遍「固件里没有对应宏」，一片红。

### 测试

- 新增 `tests/test_round14_dts.py`（13 条）：解析（单脚/多脚/phandle 忽略/中断不算/无 label 命名/
  宏名取节点标签/同名性质分节点不撞/认不出控制器记 note）、后缀集合、校验三分支。
- 宏命名踩过一次坑：`gpios` 是通用性质名，早先把性质名叠在节点标签后面，
  出来是 `DTS_LED_GPIOS_GPIOS`；现在标签优先、通用名不叠，重名才加行号区分。
- 全量 476 条全绿（skipped=4）；覆盖率 86.32%（3896 语句漏 533）。
- README 第六节加「设备树能回读」两段。

## 真机现场再造（2026-12-12，v0.13.0）

前几轮的「真实工程」都是读现成的：工程早先画好，工具只负责读。这一轮换成从空页
开始，整块板由 CLI 画出来——验证的是「别人拿到这个工具，从零开始能不能走通」。

### 现场怎么做的（全 CLI，无 GUI 点击）

1. `easyeda project open --window <wid> --project-uuid <uuid> --allow-discard-unsaved`
2. `easyeda doc ls` 拿页 uuid，`doc open <page-uuid>`（`sch read` 前必须先开页）
3. `lib search` 拿器件 uuid → `sch place --lib --uuid --x --y --designator`
   - ESP32-S3-WROOM-1（C9900163599，41 脚）→ U1
   - 10k 0603（C2073738）→ R1
   - 红色 0603 LED（C9900009051）→ D1
4. `sch connect --pin U1:4 --kind net_label --net LED_CTRL` 等 10 条，5 个网络
5. `sch save` → `result.saved=true`（必须拿到这个布尔，不拿等于没保存）
6. `python -m pincontract capture --out live-snapshot.json` → 9 个器件 / 5 个网络
7. `gen` 出 104 行头文件，0 错 0 警
8. 故意把固件写成 `#define BOARD_U1_LED_CTRL 5`，`check` 报 `PIN_NUMBER_MISMATCH`

### 真机才暴露的三个事实

- **`components[]` 里混着非器件**：图框（`sheet`）与电源/网络标记（`netflag`）也在里面，
  天生没有位号。旧代码按「器件缺位号」报警，一块干净板子一次冒出 6 条噪音。
  修法：`_NON_PART_TYPES = frozenset({"sheet","netflag","netport","bus","graphic","text"})`，
  命中就跳过、不记 dropped；真正的 `part` 缺位号仍然报。
- **`footprint` 是对象不是字符串**：`{"libraryUuid":…,"name":"WIRELM-SMD_ESP32-S3-WROOM-1","uuid":…}`。
  直接 `str()` 会把 Python repr 塞进头文件注释，取 `name` 才对（`_as_text`）。
- **41 脚模块有 `EPAD=41`**：焊盘编号与 IO 编号不是一回事，`PIN_IS_MODULE_PAD` 那条码就是为它准备的。

### 测试

`tests/test_round15_live.py` 10 条，直接读 `fixtures/live-esp32s3-led.json`：
器件三个存活 / 图框与 netflag 不告警 / 前提校验（原始快照里确实有 sheet 与 5 个 netflag）/
真 part 缺位号仍报 / footprint 不含花括号 / 网表与 EDA 一致（GND degree=4 含 U1.1）/
契约 0 错 0 警 / LED_CTRL 指向 U1.4=IO4 / 正确固件过 / 错脚号被抓。

全量 486 条全绿（skipped=4）；覆盖率 86%（3900 语句漏 534）。

## 成片补真机一幕（2026-12-12，v0.13.0 之后，纯文档与素材）

上一版成片停在「换一份真机导出的工程」，缺了最关键的一句证明：这块板是我们今天
在 EDA 里从空页画出来的。这一版把这一幕补进片子，顺手把几处与实测不符的数字改回真值。

### 片子变了什么

- 新增第 8 幕 `live`：`gen fixtures/live-esp32s3-led.json` 出 104 行头文件、零警告，
  再拿 `#define BOARD_U1_LED_CTRL 5` 跑 `check`，报「应写 4」，退出码 2。
- 幕数 16 → 17，时长 3 分 27 秒 → 3 分 50 秒（229.8s），体积 6.4 MB → 7.2 MB。
- 结尾页「两份真机快照」改「三份」——live 快照也算一份。
- 旁白改词后必须删 `demo/video/voice/<id>.mp3` 再重跑，否则缓存让你以为改了没生效。
  这次 `end.mp3` 与 `real.mp3` 都是删掉重合成的。

### 数字改回真值（都是跑出来才对上的）

- 五页快照 `gen`：文档写「可分配脚 19 / 警告 2」，实跑是 **17 / 警告 4**。四条警告
  逐条核过：两条 `DANGLING_SIGNAL`（I2C_SCL / I2C_SDA 只接主控）、两条
  `RESERVED_PIN_USED`（IO0 / IO3 是 strap 脚）。旁白里的「十九只」同步改成十七。
- `docs/SUBMIT.md` 的交付物行还是立项时的旧口径（32 条验收表 / 411 个测试 / 16 幕），
  改为 34 / 486 / 17；README 验收表实际已到 34 条。

### 现场链路断过一次，片子照实拍了

第一次重跑时 EDA 停在别的工程上，`pincontract capture` 抓图页失败，成片里出现
`EDA_CALL_FAILED` 与「获取所有器件失败」。这正是工具该有的行为（拿不到数据就报错
退出，不出假报告），但演示片里不该有。修法：
`easyeda project open --window <wid> --project-uuid <uuid> --allow-discard-unsaved`
切回 `pincontract-demo`，`doc open aa947935cee9d394` 开图页，再重跑生成。
教训：重出片前先 `easyeda health` 确认当前工程与激活图页，别假设它还在。

### 发布

- `demo/video/pincontract-demo.mp4` 7,191,969 字节，h264 + aac，1920×1080，229.75s。
- Release v0.1.0 的视频附件已 `--clobber` 覆盖成新版（旧附件 6,427,531 字节）。
- 线上播放页 https://wdfdsyhb.github.io/pincontract/ 已跟着 Pages 重建，
  页面 badge 显示「17 幕 · 3 分 50 秒」，视频直链实测 200 / 7,191,969 字节。

## 第十八轮：第二轮评审的误判与假绿（2026-12-12，v0.14.0）

第二轮评审（用户转述，原文见会话）指出的不是"几个边界 bug"，而是分类器和解析器对真实工程
写法的假设太窄：电源网络名、带后缀脚名、板卡版本条件编译、零填充编号，四类都是现场高频写法。
按"先修会误判/假绿的，再修采集闭环，再修生成闭环"的顺序改完。

### 电源/地识别：同时过宽和过窄

`roles.py` 的 `_RAIL_RE` 原来把 `VBAT_SENSE` / `PWR_EN` / `VDD_ADC` 全当供电轨，
`contract.py` 又直接跳过这些网络——电池采样脚被判成 `power`、不可分配，信号从 `signals` 里
消失，固件写 `BOARD_U1_VBAT_SENSE 4` 反被报 `NET_NOT_IN_SCHEMATIC`。而规则表自己的
`directionHints` 里写着 `VBAT_SENSE` 该当模拟输入线索——规则自己打自己。

反过来，`3.3V` / `+3.3V` / `5.0V` / `1.8V` / `3V3A` / `GNDA` / `AVCC` 这些最常见的
电源地名一个都不认，`classify_pin("IO4", "4", "3.3V")` 返回 `gpio`。

改法：判轨前先排除 `SENSE|EN|MON|ADC|FB|DIV|PG|PGOOD|FAULT|CTRL|GATE|ALERT|TRIM`
这类信号后缀（名字带电源词不等于供电）；`_RAIL_RE` 支持小数电压、字母后缀与 `GNDA/AVCC`；
新增独立的 `_GROUND_RE`，`is_power_net` 先判地再判轨。

### is_mcu 的脚名匹配没走 pin_variants（第四处）

C10 修了三处正则（`firmware_pin` / `reserved_reason` / `classify_pin`），
`roles.py` 的 `io_like` 计数是第四处，还在用原始脚名做 `P[A-K]\d{1,2}\b` 匹配。
`PB0_SPI1_SCK` 里的下划线让 `\b` 失效，`PA\d` 只救得了 PA。后果不只是 gen 报
`NO_CONTROLLER`：pcbcheck 的主控换脚检测会降级、`--list-controllers` 漏候选。
新增 `is_io_pin_name()`，逐个 `pin_variants` 套 `_GPIO_NAME_RE`，任一命中即算 IO 脚。

### 条件编译：#if 0 与板卡版本分支

`lint.py` 原来只剥注释，不理解 `#if/#ifdef/#else/#endif/#undef`。带板卡版本的头文件

```c
#if BOARD_REV == 1
#define BOARD_U1_LED_CTRL 4
#else
#define BOARD_U1_LED_CTRL 7
#endif
```

会被报"固件写的是 4"，哪怕 rev1 分支根本没启用。现在维护一个三态条件栈
（on / off / maybe）：`#if 0` 整块跳过；`--define BOARD_REV=2` 能把分支求出来；
求不出来的分支里的宏标 `conditional`，check 时降级成 `FIRMWARE_CONDITIONAL_DEFINE`（warn）
并提示用 `--define` 指定，不再直接报 mismatch。

`#ifdef/#ifndef` 只看名字在不在、不参与表达式求值——头文件卫哨 `#ifndef APP_PINS_H`
如果按 `#if` 求值会因没有值而整份文件落进"求不出"，全表变条件定义（这坑踩过，21 条测试同时红）。

### 跳过规则静默吞宏

`_SKIP_PREFIX` 是前缀匹配，`DEBUG_LED 5` / `TAG_PIN 6` 这类真引脚宏被无声吞掉；
`_NET$` 无条件跳过，`MOTOR_NET 5`（值是数字，不是网络名）也一起消失。固件里明明有
引脚定义，报告却"全绿"——最危险的假绿。

改成：配置词只允许出现在词尾（`DEBUG_LEVEL` 跳过、`DEBUG_LED` 照扫）；`*_NET` 只在
值是字符串字面量时才当网络名声明；所有跳过都记 note（上限 20 条），用户至少知道哪几行没算。

### 零填充脚号

`IO08` 生成出 `#define BOARD_U1_LED 08`，C 编译器直接报错（8 不是八进制数字）；
`010` 更隐蔽，C 解释成 8，工具按字符串 `"010"` 去比。现在生成侧一律十进制无前导零，
扫描侧按 C 语义解析八进制，`08/09` 这种非法八进制给明确 note 而不是猜一个脚号。

### 规则表两种静默失效

- 常量 `gpio` 模板（`"gpio": "2"`，不含 `$`）原来永远 return None——模板替换不出变化就
  当没命中。现在不含 `$` 直接返回模板值。
- `reservedPins` 少写 `pattern` 时 `re.match("")` 命中所有脚，全家锁死，`rules check`
  还说"没有发现问题"。现在 `RuleSet.load` 与 `reserved_reason` 都要求 pattern 非空。

### CLI 与采集的崩溃面

- `fix --patch` 剩 error 仍 exit 0 → 现在按剩余 error 返回 2（CI 只认退出码，假绿最贵）。
- `--rules` 指到目录抛 `PermissionError` 栈 → 明确报"指的是目录"。
- `explain` 读到 JSON 数组抛 `AttributeError` → 先校验顶层是对象。
- `pincontract capture --all-pages` 只 enrich 第一页 → 逐页累加；型号落在 `device.name` 时回退。
- `history` 把字符串 `"false"` 显示成 yes → 复用 `ingest._as_flag`。
- 看板 `.mute/.ok` 类未定义、`ci_comment` HTTP 失败未捕获、`benchmark --sizes abc`
  抛栈、视频工具硬编码 Windows 字体、Markdown 表格不转义竖线——一并修掉。

### 测试

新增 `tests/test_round18_audit.py`（29 条，10 个 TestCase）：电源/地分类、主控识别、
条件分支、跳过规则、八进制、规则表、CLI 契约、Markdown 转义、采集回填。
全量 **517 条全绿（skipped=4）**，覆盖率 86%（4075 语句漏 553）。
诊断码 45 → 46（新增 `FIRMWARE_CONDITIONAL_DEFINE`）。

## 发版 v0.14.0 与重录成片（2026-12-12 晚）

第十八轮的代码进 main 后（5e9011e），旁白与结尾页的「486」改成「515」（随后补两条用例到 517），成片按当时口径重录：
`demo/video/pincontract-demo.mp4` 7,208,628 字节 / 229.71s / 5513 帧 / 17 幕（原 7,191,969）。
旁白缓存坑又踩了一次——`demo/video/voice/end.mp3` 不删，改了词也照样念旧的。

发版顺序：c46edbd（视频）→ 00b716c（覆盖率语句数改回实测 4075/553）→ tag v0.14.0 指向 00b716c →
`gh release create v0.14.0 demo/video/pincontract-demo.mp4`。Release 带视频附件，
README:461 的备用地址从 v0.1.0 改指 v0.14.0 后不再是死链，实测 302 → 200 / 7,208,628 字节。

三条 CI（5e9011e / c46edbd / 00b716c）与对应 pages 部署全 success。线上页面 badge 仍是
「17 幕 · 3 分 50 秒」，视频直链与 raw 直链均 200 / 7,208,628 字节。

### 成片二次重录（同日晚）

补完 C15 与两条用例后测试数到 517，结尾页与旁白再对齐一次：旁白改成「五百多条」这种不绑死数字的说法，
结尾页写 517。成片重录后 7,204,691 字节 / 229.46s / 5507 帧，Release v0.14.0 附件已 --clobber 覆盖。

旁白不写死数字是这次学到的：每加两条用例就要重录一遍 50 秒的片子，成本全在配音与渲染上。
写「五百多条」既不夸大也不至于一改就过期。