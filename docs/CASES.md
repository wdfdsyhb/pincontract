# 测试案例包（对应立项反馈：独立案例 + 复现命令 + 运行结果 + 异常处理证据）

以下输出为 2026-12-07 起在仓库根目录陆续实测采集（C23 为 2026-12-13，C24 为 2026-12-13），非构造文本；退出码为命令本身返回值。
测试版本：`python -m pincontract --version` = pincontract 0.31.1（commit 随本轮改动更新）。工程化加固轮见 C27，复审四项缺陷修复见 C28。
单元测试 1012 条全绿（其中 4 条 bash 行为用例在本机 WSL 环境自动跳过，CI 的 ubuntu 真跑）：`python -m unittest discover -s tests`。

## 案例矩阵

| # | 案例 | 验证目标 | 复现命令 | 退出码 |
|---|------|---------|---------|--------|
| C1 | 干净工程正向生成 | 网表→头文件，溯源完整 | `python -m pincontract gen fixtures/case1-esp32s3-clean.json -o out/case1.h --markdown out/case1.md` | 0 |
| C2a | 改版漂移检测 | 抓"改图没改代码" | `python -m pincontract check fixtures/case2-esp32s3-repin.json --firmware fixtures/firmware/esp32s3-drift` | 2 |
| C2b | 同固件×旧图对照 | 不误报 | `python -m pincontract check fixtures/case1-esp32s3-clean.json --firmware fixtures/firmware/esp32s3-drift` | 0 |
| C3 | 多主控抢线 | I2C 双主控冲突 | `python -m pincontract check fixtures/case3-multi-controller.json --firmware fixtures/firmware/esp32s3-good` | 2 |
| C4 | 修复闭环 | dry-run→apply→复查 | 见下文三步 | 0 |
| C5 | STM32 HAL 生成 | 脚名→PORT/GPIO_PIN 宏，保留脚注释 | `python -m pincontract gen fixtures/case5-stm32f103.json --family stm32 --hal out/case5_hal.h -o out/case5.h` | 0 |
| C6 | 改版变更清单 | 两次快照逐脚 diff | `python -m pincontract diff fixtures/case1-esp32s3-clean.json fixtures/case2-esp32s3-repin.json` | 2 |
| C7 | **真实 EDA 工程三层校验** | 非构造快照：直读打开的 EDA 工程（3 页 + 已布线 PCB） | `python -m pincontract capture --project esp32s3-ai-module-board --all-pages --out out/real-allpages.json --with-pcb --pcb-doc df51864caabc7fae` | 0 |
| C8 | 生成物自洽 | gen 出的头文件回头过 check 必须 0 差异 | `python -m pincontract check out/demo-snapshot.json --firmware out/fw` | 0 |
| C9 | 网络名与引脚名重名 | `*_NET` 声明不得被当引脚 | 见 C9 节 | — |
| C14 | **真机现场再造** | 空页里用 CLI 画出的板，整条链路可跑通 | `python -m pincontract gen fixtures/live-esp32s3-led.json -o out/live/board_pins.h --markdown out/live/pins.md`；`check ... --firmware out/live/fw_bad.h` | 0 / 2 |
| C10 | 真实器件库的带后缀脚名 | `PA5_SPI1_SCK` 类脚名照样能解析，保留脚不漏判 | `python -m pincontract gen fixtures/case6-suffix-pins.json -o out/case6.h` | 0 |
| C15 | **板卡版本条件编译** | `#if BOARD_REV == 1` 双分支：求不出活动分支时降级成 warn，指定后按分支判 | `python -m pincontract check fixtures/case2-esp32s3-repin.json --firmware fixtures/firmware/esp32s3-boardrev`；加 `--define BOARD_REV=1` / `=2` | 0 / 2 / 0 |
| C16 | **三种真实固件方言** | AVR 寄存器名 / SPL 驼峰配对 / Arduino 常量声明都能认，且 `fix` 改号不毁语义 | 见 C16 节三条命令 | 0 / 0 / 0 |
| C17 | **第二组真实固件方言** | CubeMX 两半 / Zephyr 的 nRF 映射 / LL 库 / 8051 `sbit` 都能认，`fix` 只换编号不换形态 | 见 C17 节三条命令 | 0 / 0 / 0 |
| C18 | **第三组真实固件方言** | Mbed `PA_5` / 瑞萨 `BSP_IO_PORT` / TI `gpioPortA`+裸数字 / EFM32 逗号式都能认，`fix` 保住各家写法 | 见 C18 节四条命令 | 0 / 0 / 0 / 0 |
| C19 | **第四组真实固件方言** | PIC 位寻址 SFR（`LATBbits.LATB3` / `PORTA.RA2`）与裸脚名都能认，不折进 STM32 的 `PA2` | 见 C19 节两条命令 | 0 / 2 |
| C20 | **第五组真实固件方言** | MCUXpresso 的 `_GPIO` 后缀能配对；数字端口实例（`GPIO1` + `4U`）整对不收，不捏造假冲突 | 见 C20 节两条命令 | 0 / 1 |
| C21 | **第六组真实固件方言** | XMC 逗号式与 Silabs 宏调用能认；端口别名（`CYBSP_LED_PORT` + `5`）整对不收，不教人把能编的代码改坏 | 见 C21 节四条命令 | 0 / 0 / 1 / 3 |
| C22 | **规则缺口与高位端口** | 规则没覆盖的脚只报 warn、不给自动修复；瑞萨端口 10–15 补规则后能判对错 | 见 C22 节五条命令 | 0 / 0 / 2 / 3 / 0 |
| C23 | **条件编译的真实写法** | `#elif` 链只留命中支、两层嵌套、`#undef` 后重定义、十六进制与 `1U` 后缀都能求值 | 见 C23 节三条命令 | 0 / 2 / 0 |
| C24 | **载板排针侧契约** | 板上没有主控时，把「哪根网络落在哪个排针脚」生成成接线契约；排针靠封装识别不靠位号前缀，卡座排除，板内自足单列 | 见 C24 节三条命令 | 0 / 0 / 2 |
| C26 | **契约兼容性 / 引脚规划 / ERC-lite** | 两份契约比宏面给 SemVer 结论；spare 脚按需求分配并写理由；网表直接查四类电气问题 | `python -m pincontract compat old.json new.json`；`python -m pincontract plan fixtures/case1-esp32s3-clean.json --need "LED:2,I2C"`；`python -m pincontract erc fixtures/case1-esp32s3-clean.json` | 2 / 0 / 0 |

## C1 干净工程正向生成

```
$ python -m pincontract gen fixtures/case1-esp32s3-clean.json -o out/case1.h --markdown out/case1.md
主控 1｜可分配脚 4｜信号 10｜错误 0｜警告 0｜未解析 0
已写出 out/case1.h（87 行）
已写出 out/case1.md
```

验收点：头文件前 12 行 banner 含工程名/图页/快照 SHA-256/规则 SHA-256/重生成命令；
31 只脚逐脚列 net 与 role；未解析 0 表示无猜测填充。

## C2a 改版漂移检测（对照固件 esp32s3-drift，宏写 4，原理图已是 U1.7）

```
$ python -m pincontract check fixtures/case2-esp32s3-repin.json --firmware fixtures/firmware/esp32s3-drift
扫了 6 个引脚宏，发现 1 条差异
  [ERROR] PIN_NUMBER_MISMATCH        app_pins.h:7             BOARD_U1_LED_CTRL 指向网络 LED_CTRL，原理图上该网络挂在 U1.7（脚名 IO7，应写 7），固件写的是 4
          -> 把 BOARD_U1_LED_CTRL 改成原理图上的编号 7
```

退出码 **2**：分析完成但存在 error 级问题——这是有价值的失败，供 CI 区分。

## C2b 同固件×旧图对照

```
$ python -m pincontract check fixtures/case1-esp32s3-clean.json --firmware fixtures/firmware/esp32s3-drift
扫了 6 个引脚宏，发现 0 条差异
```

退出码 0。C2a/C2b 合起来证明：报差异只因原理图版本变化，工具本身不制造噪音。

## C3 多主控抢线（U1 与 U3 抢同一批输出驱动：LED_CTRL / BUTTON / I2C_SDA / I2C_SCL）

```
$ python -m pincontract check fixtures/case3-multi-controller.json --firmware fixtures/firmware/esp32s3-good
扫了 5 个引脚宏，发现 4 条差异
  [ERROR] NET_SHARED_BY_CONTROLLERS  app_pins.h:7             网络 LED_CTRL 同时挂了 2 个主控脚（U1.4, U3.2），固件不能各自当输出驱动
          -> 先改原理图把这条线拆开，再定固件引脚；两侧都写同一个网络是板上短接
  [ERROR] NET_SHARED_BY_CONTROLLERS  app_pins.h:8             网络 BUTTON 同时挂了 2 个主控脚（U1.5, U3.3），固件不能各自当输出驱动
          -> 先改原理图把这条线拆开，再定固件引脚；两侧都写同一个网络是板上短接
  [ERROR] NET_SHARED_BY_CONTROLLERS  app_pins.h:9             网络 I2C_SDA 同时挂了 2 个主控脚（U1.8, U3.8），固件不能各自当输出驱动
          -> 先改原理图把这条线拆开，再定固件引脚；两侧都写同一个网络是板上短接
  [ERROR] NET_SHARED_BY_CONTROLLERS  app_pins.h:10            网络 I2C_SCL 同时挂了 2 个主控脚（U1.9, U3.9），固件不能各自当输出驱动
          -> 先改原理图把这条线拆开，再定固件引脚；两侧都写同一个网络是板上短接
```

退出码 2。每条冲突给"改图"方向的修复建议，而非只报错。

## C4 修复闭环（dry-run → apply → 复查）

```
# 第一步：默认 dry-run，只打印 diff
$ python -m pincontract fix fixtures/case2-esp32s3-repin.json --firmware fixtures/firmware/esp32s3-drift
--- fixtures\firmware\esp32s3-drift\app_pins.h:7
- #define BOARD_U1_LED_CTRL     4
+ #define BOARD_U1_LED_CTRL     7
  (PIN_NUMBER_MISMATCH：4 -> 7（原理图 U1.7）)

共 1 处待改。加 --apply 才会写回文件。

# 第二步：在干净副本上真的写回（先清残留，避免 cp -r 嵌套出两份文件）
$ rm -rf /tmp/fixdemo && cp -r fixtures/firmware/esp32s3-drift /tmp/fixdemo
$ python -m pincontract fix fixtures/case2-esp32s3-repin.json --firmware /tmp/fixdemo --apply
已改写 1 个文件（1 处）          # apply 后第 7 行：#define BOARD_U1_LED_CTRL     7（对齐与宏风格保持原样）

# 第三步：复查应为 0 差异
$ python -m pincontract check fixtures/case2-esp32s3-repin.json --firmware /tmp/fixdemo
扫了 6 个引脚宏，发现 0 条差异    # 退出码 0
```

## 真实 EDA 链路案例

pincontract capture 在打开的嘉立创EDA工程上现场跑过 `sch read` → `gen`：22 器件 / 8 网络 /
104 行头文件，过程见演示视频第 4–7 幕与 [docs/WORK-SUBMIT.md](WORK-SUBMIT.md)。
离线 fixtures 是同一 `sch read` 格式的脱敏快照，两条入口共用 `gen/check/fix` 主体。

## 异常处理证据（四条异常路径的真实输出与退出码）

| 异常 | 触发方式 | 真实输出 | 退出码 |
|------|---------|---------|--------|
| 网表静音拒绝出结论 | `python -m pincontract gen fixtures/case3-netlist-muted.json` | `[NETLIST_MUTED] 网表不可用（netlistAvailable=false）：此时所有脚 net 都是 null、floatingPins 是全集，不能当成设计结论。原因：schematic netlist not generated (page has unresolved symbols)` | 1 |
| fix 误写防护 | 不加 --apply | 只打印 diff，写 `共 1 处待改。加 --apply 才会写回文件。`，文件不变 | 0 |
| LLM key 缺失 | `python -m pincontract explain out/c2.json --llm deepseek`（无环境变量） | `[explain] 缺少 API key：请设置环境变量 DEEPSEEK_API_KEY（不落盘）` | 1 |
| 快照读不了 | `python -m pincontract gen fixtures/no-such-file.json` | `[SNAPSHOT_UNREADABLE] 读不到快照 fixtures\no-such-file.json: [Errno 2] No such file or directory: 'fixtures\\no-such-file.json'` | 1 |

异常路径的共同原则：**错误信息带结构化代号（NETLIST_MUTED 等）与原因**，脚本可判定、
人可读；分析性失败（发现冲突）走退出码 2，输入性失败走 1，成功走 0。

## 自动化回归

```
$ python -m unittest discover -s tests
Ran 1012 tests in 29.1s

OK (skipped=4)
```

CI（.github/workflows/pin-contract.yml）每次 push 跑同一条命令；
PR 事件额外由 tools/ci_comment.py 把冲突报告回贴到 PR 评论（BOT_MARK 去重，评论失败不弄红已完成 job）。

## C5 STM32 HAL 生成（case5：STM32F103C8T6，脚名 PA5/PB0/PB6/PB7…）

```
$ python -m pincontract gen fixtures/case5-stm32f103.json --family stm32 --hal out/case5_hal.h -o out/case5.h --markdown out/case5.md
主控 1｜可分配脚 4｜信号 8｜错误 0｜警告 1｜未解析 0
已写出 out/case5.h（53 行）
已写出 out/case5.md
已写出 STM32 HAL 片段 out/case5_hal.h（18 行）
```

out/case5_hal.h 关键行（真实输出）：

```c
#define BOARD_LED_CTRL_PORT GPIOA
#define BOARD_LED_CTRL_PIN  GPIO_PIN_5
#define BOARD_BUTTON_PORT   GPIOB
#define BOARD_BUTTON_PIN    GPIO_PIN_0
#define BOARD_I2C_SCL_PORT  GPIOB
#define BOARD_I2C_SCL_PIN   GPIO_PIN_6
#define BOARD_I2C_SDA_PORT  GPIOB
#define BOARD_I2C_SDA_PIN   GPIO_PIN_7
```

验收点：

- PA13/PA14 接了 SWDIO/SWCLK 网络但被规则拦下：HAL 片段里以注释行说明「保留 —— SWD 调试口默认复用」，不生成宏；同时 gen 在主头文件里报 `RESERVED_PIN_USED` 警告（保留脚被接了普通信号）。
- UART0_TX/UART0_RX 归为芯片固定外设脚，不算可分配 GPIO（与 ESP32 的 TXD0/RXD0 同一策略）。
- NRST 悬空 → 复位脚注释；不猜编号。

## C6 改版变更清单（diff：回答"这次到底动了哪根线"）

```
$ python -m pincontract diff fixtures/case1-esp32s3-clean.json fixtures/case2-esp32s3-repin.json
共 2 处变更：
  PIN_NET_CHANGED  U1.4 原来接 LED_CTRL，现在悬空
  PIN_NET_CHANGED  U1.7 新接网络 LED_CTRL（原来悬空）
```

退出码 **2**（有变更）。与 C2a 互补：check 告诉固件「跟图对不上」，diff 告诉硬件「这次改版动了什么」——两者对账一致（LED_CTRL 从 U1.4 挪到 U1.7）。

### 异常处理补充（对 C6）

快照缺失时报 `SNAPSHOT_UNREADABLE` 退出 1：

```
$ python -m pincontract diff fixtures/no-such.json fixtures/case1-esp32s3-clean.json
[SNAPSHOT_UNREADABLE] 读不到快照 fixtures/no-such.json: [Errno 2] No such file or directory
```

两个相同快照时输出「两个快照完全一致，没有变更。」退出 0。

## C7 真实 EDA 工程三层校验（非构造快照）

上面 C1–C6 用 fixtures 里的快照跑；这一条是**真机链路**：直接读嘉立创EDA里打开的工程，
不经过任何手写 JSON。验证对象是本机 `esp32s3-ai-module-board`（3 页原理图 + 已布线 PCB，
46 器件 / 32 网络，ESP32-S3 DevKit 排针载板，板上无 MCU）。

### 复现命令

```
# 1. 抓快照（逐页合并 + 顺带抓 PCB 实测网络）
python -m pincontract capture --project esp32s3-ai-module-board --all-pages 
    --out out/real-allpages.json --with-pcb --pcb-doc df51864caabc7fae

# 2. 三层对账
python -m pincontract check out/real-allpages.json --firmware fixtures/firmware/esp32s3-good
```

### 实际输出（2026-12-07 17:25 实测）

```
$ python -m pincontract capture --project esp32s3-ai-module-board --all-pages --out out/real-allpages.json --with-pcb --pcb-doc df51864caabc7fae
链路检查通过
多页合并：3/3 页成功，46 个器件，32 个网络
器件名回填 14 个（来自 sch list 的库型号）
PCB 实测网络已并入快照（32 条）
已写出 out\real-allpages.json（46 个器件，32 个网络）

$ python -m pincontract check out/real-allpages.json --firmware fixtures/firmware/esp32s3-good
扫了 5 个引脚宏，发现 5 条差异
  [WARN ] PIN_NOT_IN_SCHEMATIC  app_pins.h:7  BOARD_U1_LED_CTRL=4，原理图里没有这个固件引脚号
  ...（共 5 条，全是 WARN，无 ERROR）
```

验收点：

- **原理图侧 46 器件 / 32 网络，PCB 侧 46 器件 / 32 网络**，两侧数量对齐，`PCB_NET_*` 冲突 **0 条**。
- 5 条 `PIN_NOT_IN_SCHEMATIC` 是正确结论不是误报：这块板是 DevKit **排针载板**，
  U1/U2 是 22P 排针（`HDR-TH_22P-P2.54-V-F`）不是 MCU，所以 `gen` 找不到主控、
  固件宏里的 `BOARD_U1_LED_CTRL` 自然对不上图。工具在这里报「图里没有这个脚号」而非编造，
  正是「不猜、不兜底」的体现。

### 这条案例真正验到的东西

真机上踩到三个只有跑真工程才暴露的问题，都已修掉并补了单测：

1. **跨页连接靠网络名合并，`sch read --page` 只回报本页成员。**
   P1 的 `LED_DIN` 只有 `U1.11`，P3 的 `LED_DIN` 只有 `D1.4`，板上却是两者之和；
   `--all-pages` 也不合并（`LED_DIN` 仍 `degree=1`）。单页读会让三层校验
   必然误报「板上多 X」——修复前实测 12 条假 `PCB_NET_MEMBER_MISMATCH`。
   现在 `--all-pages` 逐页读后按网名求并集、按位号合并器件。
2. **`doc ls` 的 `★`（当前激活文档标记）位置不固定。**
   前台正好是 P1 时 `★` 挤在行首，解析漏掉 P1，静默只合并 2 页——
   表面「跑通了」，实际少一页，三层校验多出 12 条假冲突。
3. **`pcb dump` 的路由参数必须两个都给。**
   只给 `--doc` 报「2 windows connected」，只给 `--project` 会落到前景原理图页
   报「needs a pcb document」。另外 `pcb dump` 会把前台文档切到 PCB，
   之后 `sch list` 报「needs a schematic document」导致器件名回填全失效——需带 `--doc` 钉住图页。

第 2 条尤其值得记：它不报错，只是悄悄少做事。真机验证的价值就在这里。


## C8 生成物自洽：头文件回头过 check 必须干净

工具生成的 `board_pins.h` 再喂回 `check`，应该 0 差异。这条不是理论要求——
真机上第一次跑就撞了 5 条假 ERROR：工具把自家产物判成问题。

### 复现命令

```
python -m pincontract gen out/demo-snapshot.json -o out/fw/board_pins.h
python -m pincontract check out/demo-snapshot.json --firmware out/fw
```

### 修复前后

| 宏 | 修复前 | 原因 | 修复后 |
|---|---|---|---|
| `BOARD_U1_SPARE_IO5=5` | `NET_NOT_IN_SCHEMATIC` ERROR | 空闲脚清单被当成接线声明，去找不存在的网络 `SPARE_IO5` | 跳过；反向校验——脚若已接信号才报 `PIN_SPARE_STALE` |
| `BOARD_U1_LOCKED_BOOT=0` | `FIRMWARE_PIN_ON_RESERVED` ERROR | 说明性宏被当成"占用了保留脚" | 跳过 |
| `BOARD_U1_PIN_COUNT 31u` | `PIN_NOT_IN_SCHEMATIC` WARN | 元信息的值也是数字，被当成引脚号 | 跳过 |

修复后同一命令输出：

```
$ python -m pincontract check out/demo-snapshot.json --firmware out/fw
扫了 35 个引脚宏，发现 0 条差异
```

### 为什么 `SPARE` 不能简单跳过

单纯跳过会让「改板后头文件过期」这个真问题漏掉。现在的逻辑是反向校验：
`SPARE_X` 指向的脚如果已经接了信号（角色不再是 `spare`），报 `PIN_SPARE_STALE`
并说明「头文件是旧的，重新跑 gen」——该报的时候照报，不该报的时候闭嘴。

回归测试在 `tests/test_lint_selfgen.py`：gen → 写文件 → parse_firmware → check
往返 0 差异；另有一条验证改版后旧头文件的 `SPARE` 宏确实会被抓出来。


## C9 真机 5 页工程：网络名与引脚名重名时不能误判

比 C8 更隐蔽的一处自相矛盾，也是真机撞出来的。

### 现象

拿 `gen` 生成的 `board_pins.h` 喂回 `check`，报一条 ERROR：

```
[ERROR] NET_NOT_IN_SCHEMATIC  board_pins.h:73
        BOARD_U1_IO0_NET 的宏名指向网络 IO0_NET，原理图里没有这个网络
```

但原理图里明明有 `IO0`，而且就接在这只脚上（`U1.27, R4.2, SW1.1`，degree=3）。

### 根因

`gen` 给每个接线宏配一条网络名声明：

```c
#define BOARD_U1_IO0 0
#define BOARD_U1_IO0_NET "IO0"
```

值 `"IO0"` 是字符串，而 `parse_firmware` 有一条 string 模式（用来认 STM32 的 `"PC13"` 这种写法）。
ESP32-S3 的引脚名恰好是 `IO0` / `IO2` 形状——**引脚名和网络名同名**，
于是网络名声明被当成引脚声明，拿 `IO0` 去查引脚表查不到，报网络不存在。

C8 修的是「值的形状像引脚号」，这条修的是「值的形状像引脚名」。同一类问题，
不同触发条件，所以 C8 的 `_generated_macro_kind` 拦不住它。

### 修复

在 `parse_firmware` 里按宏名后缀先排除网络名声明：

```python
_NET_DECL_SUFFIX = re.compile(r"_NET$")
...
if _NET_DECL_SUFFIX.search(macro):
    continue
```

### 为什么 5 页工程才撞到

`pincontract-demo`（8 条网络）里没有网络名与引脚名重名的情况，这个 bug 在演示工程上一直隐形。
换成 `esp32s3-integrated`（36 条网络，引脚名 `IO0` / `IO2` 同时是网络名）立刻暴露。
这就是为什么必须拿真工程跑，不能只靠构造 fixture。

### 5 页真机工程结果

| 项 | 值 |
|---|---|
| 图页 | 5 页（01-电源输入与USB / 02-主控与按键 / 03-音频 / 04-显示屏与接口 / 05-传感器与摇杆） |
| 器件 | 36 |
| 网络 | 36 |
| PCB | 已布线，143 个焊盘，36 条网络 |
| 图↔板对账 | 0 条冲突 |
| `gen` 结果 | 主控 1 / 可分配脚 17 / 信号 24 / 错误 0 / 警告 4 |
| 闭环自校验 | 35 个引脚宏，0 条差异 |

四条 WARN 是真实的设计问题，不是工具误报：两条 `DANGLING_SIGNAL`——`I2C_SCL`
与 `I2C_SDA` 只接了主控，图上没有任何传感器挂上去；两条 `RESERVED_PIN_USED`——
`IO0` 与 `IO3` 是 ESP32-S3 的 strap 脚，被当成普通信号用了，上电电平会影响启动模式。
工具报得对。

### 回归测试

- `tests/test_real_5page.py`：5 条，跑真机导出的 `demo/snapshot-5page-integrated.json`
- `tests/test_lint_selfgen.py::test_net_decl_macro_not_treated_as_pin`：直接锁住 `*_NET` 不进引脚列表

复现命令：

```
python -m pincontract gen demo/snapshot-5page-integrated.json -o out/integrated.h
python -m pincontract check demo/snapshot-5page-integrated.json --firmware out/_fw5
```

## C10 真实器件库的带后缀脚名（通用性缺口）

### 现象

前九个案例跑的都是**自造 fixture**，脚名是裸端口名（`IO4`、`PA5`、`PB6`）。
真实器件库里不是这么写的——ST、雅特力、沁恒的符号几乎都把多功能脚的备选功能写进脚名：

```
PA5_SPI1_SCK      PA6/ADC12_IN6      PA13_SWDIO      IO4/U1TXD
```

规则表里写的是 `^P([A-K])(\d{1,2})$`（严格锚定）。拿带后缀的脚名去 `re.match` 一条也命中不了，
结果整个工具退化成「全未解析」——换个符号库就完全不能用。

实测：造一份六脚的 STM32 快照（`PA5_SPI1_SCK` / `PA6/ADC12_IN6` / `PA13_SWDIO` 等），
修之前是 `主控 1｜可分配脚 2｜信号 5｜错误 0｜警告 1｜未解析 2`，
两只带后缀的脚直接掉进 UNRESOLVED。

### 根因

三处独立的正则都在用原始脚名做严格匹配：

| 位置 | 用途 | 后果 |
|---|---|---|
| `pincontract/contract.py:44` `firmware_pin()` | 脚名 → 固件引脚号 | 匹配不上 → 进 unresolved |
| `pincontract/contract.py:67` `reserved_reason()` | 保留脚判定 | 漏判 → SWD 脚被当普通 GPIO |
| `pincontract/roles.py:107` `classify_pin()` | 空脚/保留脚分类 | 空脚判不出 spare |
| `pincontract/roles.py` `is_mcu()` 的 `io_like` 计数 | 判断这颗器件是不是主控 | 带后缀脚名一只都数不上 → `NO_CONTROLLER`，gen 直接拒跑 |

第二处最危险：`PA13_SWDIO` 漏判成普通 GPIO 时，工具会给固件发一个"这只脚可以推挽输出"的许可。
实际上那是 SWD 调试口，占了就下不进程序。

### 修复

新增 `pincontract/pinnames.py`，只做一件事——把脚名按分隔符切段，返回「原名 + 各段」的候选序列：

```python
_SEP = re.compile(r"[/_\s()\[\]{}（）【】]+")

def variants(pin_name):
    out = [name]                       # 原名永远排第一
    for seg in _SEP.split(name):
        if seg and seg not in out:
            out.append(seg)
    return out
```

四处调用点改成按候选序列逐个试，先中先用（第四处 `is_mcu` 是第二轮评审才发现的：前三处修好了，脚名能解析，但"这颗器件算不算主控"仍用原始脚名做 `\b` 边界匹配，`PB0_SPI1_SCK` 的下划线让边界失效，PB/PC/PD 全漏）。**报告与注释继续用原始脚名**——
归一化只是查找手段，不能反过来改写证据。头文件里仍然是
`/* U1.2 (PA5_SPI1_SCK) -> LED_CTRL */`，宏值是 `"PA5"`。

点号故意不切：nRF 的 `P1.02` 里那个点是端口号的一部分，切了就把 P1 和 02 拆散。

### 结果

```
$ python -m pincontract gen fixtures/case6-suffix-pins.json -o out/case6.h
主控 1｜可分配脚 4｜信号 8｜错误 0｜警告 1｜未解析 0
已写出 out/case6.h（53 行）
```

| 脚名 | 修前 | 修后 |
|---|---|---|
| `PA5_SPI1_SCK` | UNRESOLVED | `BOARD_U1_LED_CTRL "PA5"` |
| `PB0/ADC12_IN8` | UNRESOLVED | `BOARD_U1_BUTTON "PB0"` |
| `PB6/I2C1_SCL` | UNRESOLVED | `BOARD_U1_I2C_SCL "PB6"` |
| `PA13_SWDIO` | 当普通 GPIO | `BOARD_U1_LOCKED_SWDIO "PA13"`，拦下 |
| `PA14/JTCK-SWCLK` | UNRESOLVED | `BOARD_U1_LOCKED_SWCLK "PA14"` |

### 回归测试

- `TestPinnames`：2 条，锁住切段规则与"点号不是分隔符"
- `TestRuleSet::test_suffix_pin_names_resolve`：4 条脚名映射 + 2 条"不能凭空造出端口名"
  （`SPI1_SCK` 和 `VDD_SPI` 必须仍然返回 None）
- `TestSuffixPinSnapshot`：3 条，整条链路跑 `fixtures/case6-suffix-pins.json`，
  断言 unresolved == 0、`firmwarePin` 是裸端口、SWD 保留脚不漏判

### 这个缺口是怎么发现的

不是构造 fixture 发现的。是查真实器件库时看到 ST 的符号脚名带后缀，才发现规则表一条都匹配不上。
**自造 fixture 全绿不代表通用**——这点和 C9 是同一课。

## C11 坏输入必须响亮地失败（check 的可信度）

这一节不是功能案例，是「工具会不会假装成功」的对照实验。每一条都是评审实测过的失败模式：
以前这些情况全都 `exit 0`，CI 里看着是绿的。

| 情形 | 复现命令 | 以前 | 现在 |
|---|---|---|---|
| 固件路径不存在 | `python -m pincontract check fixtures/case1-esp32s3-clean.json --firmware /nope` | exit 0 | `FIRMWARE_PATH_MISSING`，exit 1 |
| 固件是空文件 | `--firmware` 指向 `touch` 出来的空文件 | exit 0 | `FIRMWARE_EMPTY`，exit 1 |
| 固件是二进制 | `--firmware` 指向任意 `.bin` | exit 0 | `FIRMWARE_BINARY`，exit 1 |
| 文件里一个引脚宏都没有 | `--firmware` 指向只有 `int main(void)` 的 `.h` | exit 0 | 提示没扫到任何引脚宏，exit 1 |
| 契约自己就有 error | 图里没有主控（只有电阻和 LED） | 只报固件差异，契约 error 被吞 | `CONTRACT_NO_CONTROLLER` 进报告，exit 2 |

### 真实输出（2026-12-08 实测）

```
$ python -m pincontract check fixtures/case1-esp32s3-clean.json --firmware /nope
固件没扫成功，未做校验（1 个问题）：
  [FIRMWARE_PATH_MISSING] \nope：固件路径不存在
退出码 1
```

空文件与二进制同理，退出码同样是 1，区别只在诊断代号（`FIRMWARE_EMPTY` / `FIRMWARE_BINARY`）。

### 对应的回归测试

`tests/test_robustness.py` 的 `CheckMustBeTrustworthy` 一组共 7 条，把上面每一种情形
都钉成断言。这一组不追求覆盖率，它的作用是：以后谁把 `scan_firmware` 的 `problems` 从
退出码里摘掉，测试立刻红。

### 为什么这条比多支持一种写法更重要

多支持一种引脚写法，用户少踩一次坑；而 check 假绿一次，用户就再也不看这份报告了。
后者是工具存在意义的丧失，前者只是体验问题。

## C12 写回固件不能毁工程

`fix --apply` 以前是整文件 `read_text` + `write_text`，实测会：

- CRLF 换行变 LF（Windows 工程 diff 全红）
- GBK 注释变乱码（工程里几百行中文注释一起毁）
- 写回后文件编码从 GBK 变成 UTF-8，编译器开始报奇怪的错

现在按行改：编码与 BOM 从原文件探测（BOM → UTF-8 → GB18030 → latin-1），
换行逐行保留，目标行的宏名对不上就跳过并报出来（行号漂了不硬改）。

### 真实输出（2026-12-08 实测）

```
$ python -m pincontract fix fixtures/case2-esp32s3-repin.json --firmware fixtures/firmware/esp32s3-drift
--- fixtures\firmware\esp32s3-drift\app_pins.h:7
- #define BOARD_U1_LED_CTRL     4
+ #define BOARD_U1_LED_CTRL     7
  (PIN_NUMBER_MISMATCH：4 -> 7（原理图 U1.7）)

共 1 处待改。加 --apply 才会写回文件。
退出码 3
```

注意 `exit 3`：dry-run 发现有待改项时返回 3，CI 才能把「有活没干」和「干完了」区分开。
以前 dry-run 和 apply 都返回 0，流水线分不出这两种状态。

### 对应的回归测试

`FixMustPreserveBytes`（3 条：CRLF、GBK 中文注释、行号漂移跳过）+
`ApplyFailurePaths`（4 条：文件读不到、行号越界、只读文件、plan 遇到坏输入）+
`SourceDetection`（3 条：BOM、GBK、latin-1 兜底）。

## C13 规则表与生成物自洽

规则表写坏一条正则，以前要等到真正跑到那个器件才炸，而且是从 `re.match` 里甩出
`re.PatternError` —— 用户看到的是 traceback，不是「哪条规则写错了」。

现在 `RuleSet.load` 当场把每条正则编译一遍，报出规则 id 和字段名：

```
$ python -m pincontract gen fixtures/case1-esp32s3-clean.json --rules bad.json
规则表 bad.json 解析失败：familyRules 的 x.match.pinName 的正则写坏了：'(unclosed'（missing ), unterminated subpattern at position 0）
退出码 1
```

同一组还锁住三件自洽性：

| 断言 | 为什么 |
|---|---|
| ESP32-S3 的 `IO0/IO3/IO45/IO46` 必须锁，`IO2/IO12/IO15` 必须不锁 | 初代 ESP32 的 strap 规则不能误伤 S3 板子 |
| `N8R8` 模组的 `IO26–IO32` 锁，`N4` 模组的不锁 | 型号让位：更具体的规则优先 |
| `gen` 出的头文件必须过自己的 `check`（零差异） | 生成物过不了自己的校验，等于规则表在自相矛盾 |
| `--prefix MYBOARD_` 生成的宏回头过 `check --prefix MYBOARD_` 必须零误报 | 自定义前缀要贯通生成与校验两侧 |
| PlatformIO 的宏名必须是头文件宏名的子集 | 两处各起一套名字，固件里就会有两个真相 |

最后两条以前都不成立：`--prefix` 只影响生成不影响校验，于是自定义前缀的工程全是假警报；
PlatformIO 片段自己另起一套命名，跟头文件对不上。

## C14 真机现场再造（空页起手，全 CLI 画板）

前面 C7/C9 的「真实工程」都是读现成的；这一条从空页开始，器件、连线、保存全走
`easyeda` CLI，再由 `pincontract capture` 抓成快照。验证的是「别人第一次装好工具，能不能走通」。

现场命令（EDA 专业版 4.1.123 / CLI 1.25.2）：

```bash
easyeda project open --window <wid> --project-uuid <uuid> --allow-discard-unsaved
easyeda doc ls                                    # pcb PCB1 / schematic P1
easyeda doc open <page-uuid>                      # sch read 前必须先开页
easyeda lib search "ESP32-S3-WROOM-1"             # 拿器件 uuid
easyeda sch place --lib --uuid <u> --x 400 --y 320 --designator U1 --doc P1
easyeda sch connect --pin U1:4 --kind net_label --net LED_CTRL --doc P1
easyeda sch save --doc P1                         # result.saved=true
python -m pincontract capture --out out/live/live-snapshot.json
```

结果快照 `fixtures/live-esp32s3-led.json`：U1(ESP32-S3-WROOM-1) + R1(10k 0603) + D1(红色 LED)，
5 个网络（3V3 / EN / GND / LED_A / LED_CTRL），GND degree=4。

生成与校验：

```
$ python -m pincontract gen fixtures/live-esp32s3-led.json -o out/live/board_pins.h --markdown out/live/pins.md
主控 1｜可分配脚 1｜信号 2｜错误 0｜警告 0｜未解析 0
已写出 out\live\board_pins.h
  头文件 104 行
exit=0

$ python -m pincontract check fixtures/live-esp32s3-led.json --firmware out/live/fw_bad.h
扫了 1 个引脚宏，发现 1 条差异
  [ERROR] PIN_NUMBER_MISMATCH        fw_bad.h:2               BOARD_U1_LED_CTRL 指向网络 LED_CTRL，原理图上该网络挂在 U1.4（脚名 IO4，应写 4），固件写的是 5
          -> 把 BOARD_U1_LED_CTRL 改成原理图上的编号 4
exit=2
```

异常路径：这份快照第一次跑 `gen` 时冒出 6 条 `COMPONENT_WITHOUT_DESIGNATOR` 警告——原因是
`sch read` 的 `components[]` 里还带着图框（`sheet`）与 5 个电源标记（`netflag`），它们天生没有位号。
工具改成按 `componentType` 放过非器件类型，真正的 `part` 缺位号仍然报；警告数 6 → 0。
回归锁在 `tests/test_round15_live.py`（10 条，含「真 part 缺位号仍要报」的反向断言）。

## C15 板卡版本条件编译（假红与假绿的分界线）

现场最常见的写法：

```c
#if BOARD_REV == 1
#define BOARD_U1_LED_CTRL 4
#else
#define BOARD_U1_LED_CTRL 7
#endif
```

同一份头文件，v1 板 LED 在 IO4、v2 板在 IO7。工具如果只会逐行正则，就会把两条都当现状，
对着 v2 的原理图必然报"固件写的是 4"。用例固件在 `fixtures/firmware/esp32s3-boardrev/app_pins.h`，
里面同时混了四种现场写法：条件分支、配置形状名（`DEBUG_LED` / `LED_BAUD_RATE`）、
字符串网络名声明（`MOTOR_NET "MOTOR"`）、`#undef` 后重定义。

三条命令的输出（2026-12-12 实测）：

```
$ python -m pincontract check fixtures/case2-esp32s3-repin.json --firmware fixtures/firmware/esp32s3-boardrev
  注意 ...:16 LED_BAUD_RATE 名字像配置项，未当引脚扫描
  注意 ...:17 BOARD_REV_LABEL = "v1" 认不出引脚号，已跳过
  注意 ...:20 MOTOR_NET = "MOTOR" 是网络名声明，未当引脚扫描
扫了 5 个引脚宏，发现 4 条差异
  [WARN ] FIRMWARE_CONDITIONAL_DEFINE app_pins.h:8  宏在条件编译分支里定义，无法判定活动分支：…
  [WARN ] FIRMWARE_PIN_ON_SPARE       app_pins.h:15 TAG_PIN=6 指向空闲脚 U1.6，…
exit=0
```

```
$ python -m pincontract check ... --define BOARD_REV=1
扫了 4 个引脚宏，发现 4 条差异
  [ERROR] PIN_NUMBER_MISMATCH app_pins.h:8  … 原理图上该网络挂在 U1.7（脚名 IO7，应写 7），固件写的是 4
exit=2

$ python -m pincontract check ... --define BOARD_REV=2
扫了 4 个引脚宏，发现 3 条差异
  （LED_CTRL 那条消失，只剩 TAG_PIN 借空闲脚的 warn 与两条 info）
exit=0
```

三态的区别就是这条用例的意义：

| 输入 | 扫描到的宏 | 对 LED_CTRL 的判定 | 退出码 |
|---|---|---|---|
| 不给 `--define` | 5 个（两条分支都在，标 conditional） | `FIRMWARE_CONDITIONAL_DEFINE` warn | 0 |
| `--define BOARD_REV=1` | 4 个（只留 v1 分支） | `PIN_NUMBER_MISMATCH` error，应改 7 | 2 |
| `--define BOARD_REV=2` | 4 个（只留 v2 分支） | 无（写的就是 7） | 0 |

不给 `--define` 时**不硬判**是刻意的：猜错分支会给出错误结论，比"说不知道"更糟。
但也不能什么都不说——所以降级成 warn 并在消息里点名该加什么参数。

另外两个细节同在这条用例里：

- `BOARD_REV 1` 本身不是引脚。原来它会被当"引脚 1"扫进来，在多报一条 `PIN_NOT_IN_SCHEMATIC` 的同时
  掩盖真正的配置项语义。配置词表补了 `REV` 词尾。
- `BOARD_U1_BUTTON` 先被 `#undef` 再重定义，最终值 `5` 才作数。若把旧值 0 也收下，
  会多报一条指向"脚 0"的假差异。

回归用例在 `tests/test_round18_audit.py` 的 `PreprocessorBranches` 与 `SkipRules` 两组
（该文件共 31 条），覆盖 `#if 0`、`#ifdef`/`#ifndef` 卫哨、`#undef`、`--define` 三态、
配置词尾、`*_NET` 字符串值与数值值的区分、跳过记录上限。

## C16 三种真实固件方言（AVR 寄存器名 / SPL 驼峰配对 / Arduino 常量）

### 现象

规则表按"最规整的写法"设计时，会漏掉三种在真实工程里很常见的写法。三种的共同症状一样：
**不报错，静默进 `unparsed`**，用户看到的是「扫了 0 个引脚宏」或「这个宏没扫到」。

| 写法 | 例子 | 谁这么写 |
|---|---|---|
| AVR 寄存器名 | `#define LED PORTD2` / `PIND2` / `DDRB5` | AVR / ATtiny / 老 Arduino core |
| SPL 驼峰配对 | `LED_PORT GPIOA` + `LED_PIN GPIO_Pin_5` | STM32 标准外设库、沁恒 CH32 官方例程 |
| C 常量声明 | `const uint8_t ledPin = 13;` | Arduino / 一切有类型洁癖的工程 |

### 修法

- `_AVR_REG = ^(?:PORT|PIN|DDR)([A-K])(\d{1,2})$`（忽略大小写）归一成 `Pxn`。三种前缀指向
  同一只物理脚，所以归一化一致；但 `fix` 改号时保留原前缀，因为 `PORT`/`PIN`/`DDR` 分别
  是输出/输入/方向寄存器，换前缀等于改电路语义。
- `_HAL_PIN_VALUE` 改成 `re.IGNORECASE`，`GPIO_Pin_5` 与 `GPIO_PIN_5` 都认。配对成功后
  把原来那条「认不出引脚号」的 note 摘掉——配上对了那句话就成了假话。
- 加 `_C_CONST_DECL` / `_CONST_PAIR` / `_split_declarators`，`#define` 与 C 常量走同一条入库路。
  三条收窄：函数体内的常量不收；没有 `const`/`constexpr`/`static` 的变量除非名字一眼是引脚
  否则不收；名字不在引脚词表里的不收。

### 真实输出（2026-12-13 实测）

```
$ python -m pincontract check fixtures/case5-stm32f103.json --firmware fixtures/firmware/avr-attiny
  注意 fixtures\firmware\avr-attiny\app_pins.h:17 LED_PORT = PORTB 是整只端口（8 只脚）不是单只脚，未当引脚扫描，已跳过
扫了 4 个引脚宏，发现 0 条差异
exit=0

$ python -m pincontract check fixtures/case5-stm32f103.json --firmware fixtures/firmware/ch32-spl
扫了 4 个引脚宏，发现 0 条差异
exit=0

$ python -m pincontract check fixtures/case1-esp32s3-clean.json --firmware fixtures/firmware/arduino-const
  注意 fixtures\firmware\arduino-const\app_pins.h:17 delayMs 在函数体内声明，未当引脚扫描（只收文件级常量）
  注意 fixtures\firmware\arduino-const\app_pins.h:18 counter 在函数体内声明，未当引脚扫描（只收文件级常量）
扫了 4 个引脚宏，发现 0 条差异
exit=0
```

漂移与修复（`avr-attiny-drift`，四条各差一号）：

```
$ python -m pincontract check fixtures/case5-stm32f103.json --firmware fixtures/firmware/avr-attiny-drift
扫了 4 个引脚宏，发现 4 条差异
  [ERROR] PIN_NUMBER_MISMATCH  app_pins.h:8  BOARD_U1_LED_CTRL 指向网络 LED_CTRL，原理图上该网络挂在 U1.2（脚名 PA5，应写 PA5），固件写的是 PA4
  [ERROR] PIN_NUMBER_MISMATCH  app_pins.h:9  BOARD_U1_BUTTON 指向网络 BUTTON，原理图上该网络挂在 U1.3（脚名 PB0，应写 PB0），固件写的是 PB1
  [ERROR] PIN_NUMBER_MISMATCH  app_pins.h:10 BOARD_U1_I2C_SCL 指向网络 I2C_SCL，原理图上该网络挂在 U1.4（脚名 PB6，应写 PB6），固件写的是 PB5
  [ERROR] PIN_NUMBER_MISMATCH  app_pins.h:11 BOARD_U1_I2C_SDA 指向网络 I2C_SDA，原理图上该网络挂在 U1.5（脚名 PB7，应写 PB7），固件写的是 PB6

$ python -m pincontract fix fixtures/case5-stm32f103.json --firmware <copy> --apply
- #define BOARD_U1_LED_CTRL   PORTA4      + PORTA5
- #define BOARD_U1_BUTTON     PINB1       + PINB0
- #define BOARD_U1_I2C_SCL    DDRB5       + DDRB6
- #define BOARD_U1_I2C_SDA    PORTB6      + PORTB7
已改写 1 个文件（4 处）
复验：剩余 0 条 error
```

四条前缀全保住。若统一改成 `PA5`，编译能过，但那四行代码的语义全变了。

Arduino 常量那条验的是不能把分号吃掉：

```
- const uint8_t BOARD_U1_LED_CTRL = 4;   // 该改成 7
+ const uint8_t BOARD_U1_LED_CTRL = 7;   // 该改成 7
```

### 对应的回归测试

`tests/test_round20_dialects.py`（22 条，四组）：

- `AvrRegisterTest`：三种前缀归一一致（含小写 `portd2`）、`PB5` 仍走 port_name、裸端口返回
  None 且理由含「整只端口」、fixture 四脚值/样式断言、对 case5 无 error。
- `SplPairTest`：驼峰配对出 `stm32_hal_pair`、HAL 下划线仍 work、单边不猜、配对后 note 被摘。
- `ConstDeclTest`：四种拼写、一行多声明按顶层逗号切、`map(1, 2, 3)` 不当分隔符、
  函数体内带 note、`int retry_count = 3` 静默、`const int bufferSize = 64` 有 note 但不收、
  `int ledPin = 13` 能收。
- `DialectFixTest`：常量改完保住 `;` 与注释、AVR 前缀保留、drift 四条全改（`applied == 4`）
  且改完 0 error。

### 为什么"假红"比"漏收"更该防

漏收，用户会发现"这个宏没扫到"，然后去查；假红，用户会开始不信整份报告——一旦有一份报告
把 `bufferSize` 报成引脚 64，后面十七条真冲突也会被当成噪声划过去。所以三条收窄宁可漏，
不可错。


## C17 第二组真实固件方言（CubeMX 两半 / Zephyr 的 nRF 映射 / LL 库 / 8051 位声明）

第一组（C16）补完，换一批真实工程再试，又漏了四类。共同点还是那句：认不出不可怕，
认不出还报「0 差异」最坏。

### 现象

四份工程直接喂进去，一条脚都认不出：

```c
/* CubeMX 生成的 main.h —— 后缀是 _Pin 与 _GPIO_Port，不是 _PIN / _PORT */
#define LED_CTRL_Pin       GPIO_PIN_5
#define LED_CTRL_GPIO_Port GPIOA

/* Zephyr 的 nRF 工程 —— 端口与脚号在函数参数里 */
#define LED_CTRL NRF_GPIO_PIN_MAP(0, 4)

/* STM32 LL 库 —— 多一个 LL_ 前缀 */
#define LED_CTRL_Pin LL_GPIO_PIN_5

/* 8051（STC/AT89）—— Keil C51 的关键字扩展，既不是 #define 也没有类型关键字 */
sbit LED = P1^0;
```

### 修法

| 缺口 | 成因 | 改法 |
|---|---|---|
| CubeMX 两半 | 配对逻辑只认 `_PORT` / `_PIN` 后缀 | 后缀表补 `_GPIO_Port` / `_Pin`，长后缀先试（否则 `_GPIO_Port` 会被 `_Port` 抢先切成 `LED_GPIO`） |
| LL 库 | `_HAL_PIN_VALUE` 是 `^GPIO_Pin_(\d+)$` | 改成 `^(?:LL_)?GPIO_Pin_(\d+)$`，前缀原样留着 |
| nRF 映射 | 只认 `P1.02` 这种字面形态 | 加 `NRF_GPIO_PIN_MAP(p, n)` / `NRF_PIN(p, n)` 两条，解出端口与脚号 |
| 8051 `sbit` | 不是 `#define`、不是 `const`，两条路都匹配不到 | 单开一条 `sbit NAME = P1^0;` 的声明路，值归一成 `P1.0` |

顺带补的一条：8051 主控识别。`STC89C52RC` / `AT89C52` / `STC15W408AS` 原来都判不出 MCU，
整张图没有 controllers，`sbit` 收上来也对不上任何脚。强词表补 `stc8` / `stc12` / `stc15` /
`stc89` / `at89` / `at90`——只认带数字的型号，裸 `stc` 会误伤别的器件。

### 真实输出

```
$ python -m pincontract check fixtures/case7-nrf52840.json --firmware fixtures/firmware/nrf-zephyr
固件引脚 4｜宏指向 4｜已核对 4｜错误 0｜警告 0
```

四只脚两种写法混着用（映射函数 + `P0.26`），全部对上：

```
BOARD_U1_LED_CTRL  P0.4   nrf_map    NRF_GPIO_PIN_MAP(0, 4)
BOARD_U1_BUTTON    P0.5   nrf_map    NRF_PIN(0, 5)
BOARD_U1_I2C_SDA   P0.26  nrf_port   P0.26
BOARD_U1_I2C_SCL   P0.27  nrf_port   P0.27
```

```
$ python -m pincontract check fixtures/case8-stc89.json --firmware fixtures/firmware/stc89-sbit
固件引脚 4｜宏指向 4｜已核对 4｜错误 0｜警告 0
```

```
$ python -m pincontract check fixtures/case5-stm32f103.json --firmware fixtures/firmware/cubemx-main
固件引脚 4｜宏指向 4｜已核对 4｜错误 0｜警告 0
```

### fix 也得跟上，否则报了冲突一条都改不了

三条改写规则，都是「只换编号，不换形态」：

```
- sbit BOARD_U1_LED_CTRL = P1^1;   /* 该改成 P1^0 */
+ sbit BOARD_U1_LED_CTRL = P1^0;   /* 该改成 P1^0 */

- #define BOARD_U1_LED_CTRL_Pin       GPIO_PIN_6
- #define BOARD_U1_LED_CTRL_GPIO_Port GPIOB
+ #define BOARD_U1_LED_CTRL_Pin       GPIO_PIN_5
+ #define BOARD_U1_LED_CTRL_GPIO_Port GPIOA
```

`P1^0` 的 `^` 是位寻址，不是装饰——改写成 `"P1.0"` 编译器直接报错。CubeMX 两半必须分开改：
配对后的宏名 `BOARD_U1_LED_CTRL` 在文件里根本不存在，只有 `_Pin` 与 `_GPIO_Port` 两行；
整行替换成 `"PA5"` 会让 CubeMX 下次生成时覆盖掉，也丢掉「引脚掩码」与「端口基址」的语义区别。

### 对应的回归测试

`tests/test_round21_dialects2.py`（23 条，四组）：

- `CubeMxPairTest`：两半配对、长后缀优先、`raw_value` 与固件原样逐字一致、单边不猜、
  fixture 对 case5 无 error。
- `LlPrefixTest`：`LL_GPIO_PIN_n` 照样配对。
- `NrfMapTest`：映射函数解出端口与脚号、容忍空格、字面写法保留作者写的位数（`P1.2` 不补成
  `P1.02`）、比较层统一补两位、混合写法对同一张图 0 差异。
- `Sbit8051Test`：`P1^0` 归一、`sbit` 声明入库、尾注释不进值、函数体内的跳过、
  四款 8051 芯片认得出、`W25Q64` 这类存储芯片仍判不是 MCU、fixture 对 case8 无 error。
- `Dialect2FixTest`：`sbit` 保住 `^` 形态、drift 四条全改且改完 0 error、CubeMX 两半分开改、
  `LL_GPIO_PIN_6` 前缀存活。

### 一处刻意的取舍

`raw_value` 一律抄固件里的原值（`GPIOA + GPIO_PIN_5` / `GPIOA + GPIO_Pin_5` / `GPIOA + LL_GPIO_PIN_5`），
不统一成一种写法。报告是给人读的，CubeMX 工程的人看到 `GPIO_Pin_5` 才认得出自己那两行；
统一成下划线式虽然「好看」，却让人对不上代码。

## C18 第三组真实固件方言（Mbed / 瑞萨 FSP / TI 两半式 / EFM32 逗号式）

第二组（C17）补完，再换一批工程。这四类有个共同点：**端口与脚号分开写时，只认半边等于没认**。

### 现象

```c
/* ARM Mbed OS —— 端口字母 + 下划线 + 脚号 */
#define LED_CTRL  PA_5

/* 瑞萨 RA + FSP —— 两位十进制端口 + 两位十进制脚号 */
#define LED_CTRL  BSP_IO_PORT_00_PIN_04

/* TI SimpleLink / MSP432 / CC13xx —— 端口不是 GPIOx，脚号是裸数字 */
#define LED_CTRL_PORT  gpioPortA
#define LED_CTRL_PIN   4

/* Silicon Labs EFM32 —— 端口与脚号在同一行的逗号式 */
#define LED_CTRL  gpioPortA, 5
```

四份工程喂进去，`unparsed` 里一条不落。

### 修法

| 缺口 | 成因 | 改法 |
|---|---|---|
| Mbed `PA_5` | 只认 `Pxn` 与 `GPIO_PIN_n` | 加 `^P([A-K])_(\d{1,2})$` → `PA5`（`mbed_pin`） |
| 瑞萨 `BSP_IO_PORT_00_PIN_04` | 形态完全没见过 | 加 `^BSP_IO_PORT_(\d{2})_PIN_(\d{2})$`，端口去前导零、脚号保两位 → `P004`（`renesas_bsp`） |
| TI `gpioPortA` + `4` | 端口正则只认 `GPIO[A-K]`；脚号半边是裸数字，被当成独立引脚 | 端口正则改 `^(?:GPIO|gpioPort)([A-K])$`；配对逻辑从 `pins` 里也收脚号半边，裸数字按同一套八进制口径换算 |
| EFM32 `gpioPortA, 5` | 逗号式不是两个宏 | 加 `^gpioPort([A-K])\s*,\s*(\d{1,2})$` → `PA5`（`efm32_pair`） |

顺带一条：瑞萨 RA 的符号脚名是 `P004` 这种通用形态，`pin-rules.json` 里没有对应家族规则，
`firmwarePin` 就是空的，`check` 会拿**物理脚号 2** 去比固件写的 `P004`，四条全报漂移（假红）。
补 `renesas-ra-p` 规则（`^P(\d)(\d{2})$` → `P$1$2`，`family` 限定 `r7fa` / `ra4m1` / `ra4m2` / `ra6m`）
之后才是 0 差异。家族限定不能省：同形的 `P004` 在别的厂家里是别的东西。

`roles.py` 的 MCU 强词表同时补了 `r7fa` / `ra4m1` / `ra4m2` / `ra6m`、`msp432` / `cc13` / `cc26`、
`efm32` / `efr32`——这几家的符号脚名都是 `PA5` 这种通用形态，靠脚名认不出主控，只能靠型号前缀。
认不出主控，整张图就没有 controllers，脚名收上来也对不上任何一只脚。

### 真实输出

```
$ python -m pincontract check fixtures/case5-stm32f103.json --firmware fixtures/firmware/mbed-pins
扫了 4 个引脚宏，发现 0 条差异

$ python -m pincontract check fixtures/case9-renesas-ra4m1.json --firmware fixtures/firmware/renesas-fsp
扫了 4 个引脚宏，发现 0 条差异

$ python -m pincontract check fixtures/case5-stm32f103.json --firmware fixtures/firmware/ti-simplelink
扫了 4 个引脚宏，发现 0 条差异

$ python -m pincontract check fixtures/case5-stm32f103.json --firmware fixtures/firmware/efm32-pair
扫了 4 个引脚宏，发现 0 条差异
```

四种写法归一到同一只脚：

```
BOARD_U1_LED_CTRL  PA5   mbed_pin        PA_5
BOARD_U1_LED_CTRL  P004  renesas_bsp     BSP_IO_PORT_00_PIN_04
BOARD_U1_LED_CTRL  PA5   stm32_hal_pair  gpioPortA + 5
BOARD_U1_LED_CTRL  PA5   efm32_pair      gpioPortA, 5
```

### fix 也得跟上，否则报了冲突一条都改不了

写错一份（`mbed-pins-drift` / `renesas-fsp-drift` / `ti-simplelink-drift` / `efm32-pair-drift`），
`fix` 的输出全部「只换编号，不换写法」：

```
- #define BOARD_U1_LED_CTRL  PA_4
+ #define BOARD_U1_LED_CTRL  PA_5

- #define BOARD_U1_LED_CTRL  BSP_IO_PORT_01_PIN_04
+ #define BOARD_U1_LED_CTRL  BSP_IO_PORT_00_PIN_04

- #define BOARD_U1_LED_CTRL_PORT  gpioPortB
+ #define BOARD_U1_LED_CTRL_PORT  gpioPortA
- #define BOARD_U1_LED_CTRL_PIN   4
+ #define BOARD_U1_LED_CTRL_PIN   5

- #define BOARD_U1_LED_CTRL  gpioPortB, 5
+ #define BOARD_U1_LED_CTRL  gpioPortA, 5
```

四条都是硬要求，不是风格偏好：`PA5` 在 Mbed 里不是合法宏；`BSP_IO_PORT_0_PIN_4` 这个宏不存在
（必须两位定长）；TI 的端口半边是 `GPIO_Port` 指针常量，写成 `"PA5"` 编译不过；EFM32 的逗号式
只改前半截会拼出 `"PA5" 5` 这种废行——第一版就是这么错出去的，被 drift 用例抓住。

### 对应的回归测试

`tests/test_round22_dialects3.py`（24 条，五组）：

- `MbedPinTest`：归一、与 `PA5` 比较一致、不抢 `GPIO_PIN_5`、fixture 对 case5 无 error。
- `RenesasFspTest`：两位定长归一（端口去零 / 脚号保零）、`pin-rules.json` 推得出 `firmwarePin`、
  fixture 对 case9 无 error、`R7FA4M1AB3CFM` 认得出是 MCU。
- `TiPortTest`：裸数字两半配对、`raw_value` 抄原值、八进制 `010` → 8、`08` 不配、
  单边不猜、fixture 对 case5 无 error。
- `Efm32PairTest`：逗号式归一、单写端口不算脚、fixture 无 error、EFM32/EFR32/MSP432/CC1352 认得出。
- `Dialect3FixTest`：四种写法各改一遍，且都不出现 `"PA5"` 字面量；TI drift 报且只报 1 条
  `PIN_NUMBER_MISMATCH`，`expected` 是 `PA5`。

### 一处刻意的取舍

瑞萨的 `P004` 与 nRF 的 `P0.04` 长得像，但**没有**合并成同一个规范形态。它们是两家不同的编号体系，
合并会让 `check` 把 nRF 工程里写 `P0.04` 的脚认成瑞萨的 0 号口 4 号脚，反过来也一样。
只在 `_norm` 里对 `P<数字>.<数字>` 补两位（`P0.4` 与 `P0.04` 同一只脚），不跨家族对齐。


## C19 第四组真实固件方言（PIC 位寻址 SFR）

前三组补完，第四批工程又换了一类错法。这次不是「写法没见过」，是**认错家**。

### 现象

```c
/* XC8：外层是寄存器，内层才是脚 */
#define BOARD_U1_LED_CTRL   LATBbits.LATB3

/* XC16 / XC32 省掉 bits */
#define BOARD_U1_BUTTON     PORTA.RA2

/* 有人干脆直接写脚名（与符号脚名同形） */
#define BOARD_U1_I2C_SCL    RC3
```

三种写法原来全进 `unparsed`。但真正危险的不是漏收，是**收错**：
PIC 的 `RA2` 与 STM32 的 `PA2` 长得像，若把 PIC 的端口折成 `PA2`，
同一块板同时有 PIC 与 STM32 时图板对账会串台，两条网络的成员混在一起。

### 修法

| 写法 | 归一成 | 为什么 |
|---|---|---|
| `LATBbits.LATB3` / `PORTAbits.RA2` / `PORTA.RA2` | `RB3` / `RA2`（`pic_sfr`） | 外层 `PORT`/`LAT`/`TRIS` 是三个不同寄存器（输入 / 输出 / 方向），指向同一只脚；内层才是脚 |
| `RB3`（裸脚名） | `RB3`（`pic_bare`） | 与符号脚名同形，直接透传；只认 `R` 前缀，`Pxn` 留给 STM32 |

两条收窄：

- **内外层端口字母必须一致**。`PORTAbits.RB3` 在真芯片上不存在（PORTA 的 SFR 里没有 RB3），
  写错了不猜，进 `unparsed` 并说明理由。
- **归一成 `RA2` 而不是 `PA2`**。PIC 的 A 是 PORTA、STM32 的 A 是 GPIOA，两套编号体系；
  折成一个等于让两家的脚互相冒充。规则表里 `pic-ra-rb` 也单独一条（`family` 限定 `pic10` 到 `pic32`）。

`roles.py` 不用改：`pic18` / `pic16` / `pic24` / `pic32` 这些型号前缀本来就在强词表里。

### 真实输出

```
$ python -m pincontract check fixtures/case10-pic18f45k22.json --firmware fixtures/firmware/pic-xc8
扫了 4 个引脚宏，发现 0 条差异
```

写错一份（LED 从 RB3 挪到 RB5、按键从 RA2 挪到 RA3）：

```
$ python -m pincontract check fixtures/case10-pic18f45k22.json --firmware fixtures/firmware/pic-xc8-drift
扫了 4 个引脚宏，发现 2 条差异
  [ERROR] PIN_NUMBER_MISMATCH  app_pins.h:5  BOARD_U1_LED_CTRL 指向网络 LED_CTRL，原理图上该网络挂在 U1.5（脚名 RB3，应写 RB3），固件写的是 RB5
          -> 把 BOARD_U1_LED_CTRL 改成原理图上的编号 RB3
  [ERROR] PIN_NUMBER_MISMATCH  app_pins.h:6  BOARD_U1_BUTTON 指向网络 BUTTON，原理图上该网络挂在 U1.6（脚名 RA2，应写 RA2），固件写的是 RA3
          -> 把 BOARD_U1_BUTTON 改成原理图上的编号 RA2
```

### fix 要保住 SFR 的两层结构

```
$ python -m pincontract fix fixtures/case10-pic18f45k22.json --firmware fixtures/firmware/pic-xc8-drift
--- fixtures\firmware\pic-xc8-drift\app_pins.h:5
- #define BOARD_U1_LED_CTRL   LATBbits.LATB5
+ #define BOARD_U1_LED_CTRL   LATBbits.LATB3
--- fixtures\firmware\pic-xc8-drift\app_pins.h:6
- #define BOARD_U1_BUTTON     PORTAbits.RA3
+ #define BOARD_U1_BUTTON     PORTAbits.RA2
共 2 处待改。加 --apply 才会写回文件。
```

换端口时**外层也要换**：`LATBbits.LATB5` 改成 `RC1` 时输出 `LATCbits.LATC1`，
不是 `LATBbits.LATC1`——后者在真芯片里不存在（LATB 的 SFR 里没有 RC1）。
这一条是 drift 用例逼出来的：第一版只改了内层，拼出的行编不过，测试断言「不许出现」才抓住。

### 对应的回归测试

`tests/test_round23_dialects4.py`（12 条，两组）：

- `PicSfrTest`：三种写法归一一致、`LAT`/`PORT`/`TRIS` 指向同一只脚、不折进 STM32 的 `PA2`、
  内外层端口不一致时不猜、裸脚名透传、fixture 对 case10 无 error 且无 `unparsed`、
  `PIC18F45K22` 认得出是 MCU、规则表推得出 `firmwarePin`。
- `PicFixTest`：改号保住 SFR 形态、drift 两条全改且改完 0 error、不许出现 `"RB3"` 字面量、
  换端口时外层跟着换。

### 一处刻意的取舍

`P13_0`（瑞萨 RL78）没有加。它长得像 MSP430 的 `P1_2`，但 `13` 是**两位端口号**、
`0` 是脚号，按 `_MSP_P` 走会变成 `P1.3` 再拼个 `_0`——错得比不认更糟。
要加就得给 RL78 单独一条正则与家族限定，这一版先让它进 `unparsed` 并写明「认不出引脚号」。

## C20 第五组真实固件方言（NXP MCUXpresso 的 `_GPIO` 后缀 / 数字端口实例）

第五批探针换到 NXP：MCUXpresso SDK 生成的 `board.h` 把端口写成 `_GPIO` 后缀，
而 i.MX RT 这类芯片的端口根本不是一个字母，是 `GPIO1` 这种**实例编号**。

### 现象

```c
/* MCUXpresso：后缀是 _GPIO，不是 _PORT */
#define BOARD_U1_LED_CTRL_GPIO     GPIOA
#define BOARD_U1_LED_CTRL_PIN      5

/* i.MX RT / LPC 的 BSP：端口是数字实例 */
#define BOARD_U1_LED_CTRL_GPIO     GPIO1
#define BOARD_U1_LED_CTRL_PIN      4U
```

第一种原来两半都认不出——`_HAL_HALF_SUFFIXES` 里只有 `_PORT` / `_Port` / `_PIN` / `_Pin` / `_GPIO_Port`，
没有 `_GPIO`。第二种更糟：两半各自被当成了独立引脚（`GPIO1` 走 `_GPIO_SHORT` 归一成 `1`、
`4U` 归一成 `4`），于是 `check` 报「引脚 1 被两个网络占用」——一条凭空捏造的冲突，
比不认更伤，因为用户会照着它去改板子。

### 修法

| 写法 | 结果 | 为什么 |
|---|---|---|
| `X_GPIO GPIOA` + `X_PIN 5` | 配成 `PA5`（`stm32_hal_pair`） | 后缀表加 `("_GPIO", "port")`，排在 `_GPIO_Port` 之后、`_PORT` 之前（长后缀先试） |
| `X_GPIO GPIO1` + `X_PIN 4U` | **整对不收**，留一条说明 | 规则表里没有 `GPIO1` 这种家族的脚名（原理图写 `GPIO_AD_B0_04`），硬配会捏出假冲突 |

数字端口那对的撤下要点：

- 端口半边有两个去处。`GPIOA` 这种字母口进 `unparsed`，`GPIO1` 会被 `_GPIO_SHORT` 当引脚收进 `pins`——
  两处都得找，只摘一处会留下半条假引脚。
- 撤的是**整对**，不是半边。留下 `4U` 变成「引脚 4」照样是假冲突，只是从 1 号挪到 4 号。
- 每个前缀只留一条说明，写清是哪只实例：
  `BOARD_U1_LED_CTRL 端口是数字实例（GPIO1），本工具没有该家族的脚名规则，未当引脚扫描`。
- 整个工程都是这种写法时，`check` 退 1 并直说原因，不让人去查路径——
  这类工程的路径完全是对的，说「检查路径」等于指错方向。

```python
# pincontract/lint.py
_HAL_HALF_SUFFIXES = (("_GPIO_Port", "port"), ("_GPIO", "port"), ("_PORT", "port"),
                      ("_Port", "port"), ("_PIN", "pin"), ("_Pin", "pin"))
_HAL_PORT_INSTANCE = re.compile(r"^GPIO(\d{1,2})$", re.IGNORECASE)
```

### 真实输出

```
$ python -m pincontract check fixtures/case5-stm32f103.json --firmware fixtures/firmware/nxp-gpio-suffix --rules fixtures/pin-rules.json
扫了 4 个引脚宏，发现 0 条差异

$ python -m pincontract check fixtures/case5-stm32f103.json --firmware fixtures/firmware/nxp-mcuxpresso --rules fixtures/pin-rules.json
扫到 0 个引脚宏，这次一条差异都没比对
注意 fixtures\firmware\nxp-mcuxpresso\app_pins.h:5 BOARD_U1_LED_CTRL 端口是数字实例（GPIO1），本工具没有该家族的脚名规则，未当引脚扫描
注意 fixtures\firmware\nxp-mcuxpresso\app_pins.h:7 BOARD_U1_BUTTON 端口是数字实例（GPIO1），本工具没有该家族的脚名规则，未当引脚扫描
没扫到任何引脚宏：这份固件的引脚写成了「数字端口实例 + 脚号」两半（如 GPIO1 + 4U），本工具还没有该家族的脚名规则，两半都没有当引脚扫描。这次校验没有意义。
（退出码 1）
```

### 一处刻意不做

给 `GPIO1` 这种实例口编一套脚名规则，让 `GPIO1 + 4U` 配成 `GPIO_AD_B0_04` 再与原理图比。
问题是 i.MX RT 的脚名是 `GPIO_AD_B0_04` / `GPIO_B1_02` 这种「实例 + 组 + 序号」三段式，
组名（AD / B / SD）与脚号不是一一对应，得靠芯片的 pinmux 表——那是几 MB 的器件数据，
本工具不内置器件库，硬编一个只会对某几颗芯片对、别的全错。宁可不认，也不给半对的答案。

## C21 第六组真实固件方言（XMC 逗号式 / Silabs 宏调用 / 端口别名）

第六批探针换到 Infineon 与 Silicon Labs，顺带把 ModusToolbox 的 BSP 宏也试了。三种写法里，
前两种是漏收，第三种是**又一种假红**——比漏收更伤人，因为报告会教用户把能编译的代码改坏。

### 现象

```c
/* Infineon XMC（DAVE 生成）：端口是数字，脚号在同一行的逗号后 */
#define BOARD_U1_LED_CTRL   XMC_GPIO_PORT0, 4
#define BOARD_U1_BUTTON     XMC_GPIO_PORT0, 5

/* Silicon Labs Gecko SDK：整只脚是一个宏调用 */
#define BOARD_U1_LED_CTRL   SL_GPIO_PORT_A_PIN(5)
#define BOARD_U1_BUTTON     SL_GPIO_PORT_B_PIN(0)

/* ModusToolbox BSP：端口是别名，定义在别的文件里 */
#define BOARD_U1_LED_CTRL_PORT     CYBSP_LED_PORT
#define BOARD_U1_LED_CTRL_PIN      5
```

前两种原来整条进 `unparsed`：`_DEFINE_RE` 把值切到第一个空白/逗号处，`XMC_GPIO_PORT0,` 这种
带逗号的值根本没有归一分支；`SL_GPIO_PORT_A_PIN(5)` 更是一个宏调用，不是端口名也不是整数。

第三种最麻烦。端口那一半 `CYBSP_LED_PORT` 认不出（本工具不做跨文件宏展开），但脚号那一半
`5` 认得出——它被当成独立引脚 5，于是 `check` 报：

```
[ERROR] PIN_NUMBER_MISMATCH  BOARD_U1_LED_CTRL 指向网络 LED_CTRL，原理图上该网络挂在 U1.2
        （脚名 PA5，应写 PA5），固件写的是 5
```

照这条建议把 `5` 改成 `PA5`，编不过——`_PIN` 那一半是给 `HAL_GPIO_WritePin(port, pin, ...)`
用的纯脚号，不是脚名。

### 修法

| 写法 | 结果 | 为什么 |
|---|---|---|
| `XMC_GPIO_PORT0, 4` | `P0.4`（`xmc_pair`） | 新增 `_XMC_PAIR`；端口去前导零、脚号不补零（手册写 `P0.4`，不写 `P0.04`） |
| `SL_GPIO_PORT_A_PIN(5)` | `PA5`（`silabs_sl`） | 新增 `_SILABS_PIN`，端口字母与脚号都在括号里 |
| `X_PORT CYBSP_LED_PORT` + `X_PIN 5` | **整对不收**，留一条说明 | 端口是别名，认不出就是认不出；只留脚号半边必假红 |

三条非显然判断：

- **XMC 的脚号不补零**。nRF 的 `P0.04` 补两位是作者自己的写法（`P0.4` 与 `P0.04` 都有人写，
  比较层用 `_norm` 对齐）；XMC 手册统一写 `P0.4`，补零反而让人对不上自己代码里的 `PORT0, 4`。
  所以 `normalize_pin_value` 出 `P0.4`，而 `_norm` 比较时仍按 nRF 口径补两位——两套口径各管一头。
- **别名整对撤下，不是撤半边**。撤掉端口那一半、留下 `5`，那还是「引脚 5」，假冲突只是换个编号。
  和第五组 NXP 数字实例是同一套处理（`_skip_unresolved_port_pairs`），撤完每个前缀留一条 note。
- **三条排除必须留着**，否则会把正常写法误撤：字母口 `GPIOA` / `gpioPortA`（正常配对）、
  AVR 裸端口 `PORTB`（有自己那句「整只端口」说明）、名字碰巧以 `_GPIO` 结尾但值是脚号的
  `APP_EN_AS_GPIO GPIO_NUM_3`（能归一成 3，是脚号不是端口）。

### 真实输出

对准的工程（`fixtures/firmware/xmc-dave` 对 `case7-nrf52840`）：

```
$ python -m pincontract check fixtures/case7-nrf52840.json --firmware fixtures/firmware/xmc-dave --rules fixtures/pin-rules.json
扫了 4 个引脚宏，发现 0 条差异
[exit 0]
```

> 这里 XMC 的 `P0.4` 与 nRF 的 `P0.04` 归一后同形，是**编号体系的巧合**，不是同一颗芯片。
> 本工具比的是编号，不比型号——拿一块 nRF 的原理图去校验一份 XMC 固件，只要脚号对得上就不报。
> 这是设计边界，不是漏洞：规则表按脚名形态匹配，家族限定只用在会串台的地方（PIC 的 `RAn`）。

```
$ python -m pincontract check fixtures/case5-stm32f103.json --firmware fixtures/firmware/silabs-sl --rules fixtures/pin-rules.json
扫了 4 个引脚宏，发现 0 条差异
[exit 0]
```

别名工程（`psoc6-alias` 对 `case5`）：

```
$ python -m pincontract check fixtures/case5-stm32f103.json --firmware fixtures/firmware/psoc6-alias --rules fixtures/pin-rules.json
扫到 0 个引脚宏，这次一条差异都没比对
[exit 1]

注意 fixtures\firmware\psoc6-alias\app_pins.h:6 BOARD_U1_LED_CTRL 端口是别名（CYBSP_LED_PORT），
     定义不在本文件里，本工具不做跨文件宏展开，未当引脚扫描
注意 fixtures\firmware\psoc6-alias\app_pins.h:8 BOARD_U1_BUTTON 端口是别名（CYBSP_SW_PORT），
     定义不在本文件里，本工具不做跨文件宏展开，未当引脚扫描
没扫到任何引脚宏：这份固件的引脚写成了「端口别名 + 脚号」两半（如 CYBSP_LED_PORT + 5），
别名定义不在被扫描的源码里，本工具不做跨文件宏展开，两半都没有当引脚扫描。这次校验没有意义。
```

退 1 是「没比成」而不是「比对失败」，提示直说是哪一类写法，不会让人去查路径。

### fix 改号：只换编号，不换形态

```
$ python -m pincontract fix fixtures/case7-nrf52840.json --firmware fixtures/firmware/xmc-dave-drift --rules fixtures/pin-rules.json
--- fixtures\firmware\xmc-dave-drift\app_pins.h:5
- #define BOARD_U1_LED_CTRL   XMC_GPIO_PORT0, 6
+ #define BOARD_U1_LED_CTRL   XMC_GPIO_PORT0, 4
  (PIN_NUMBER_MISMATCH：XMC_GPIO_PORT0, 6 -> XMC_GPIO_PORT0, 4（原理图 U1.2））
--- fixtures\firmware\xmc-dave-drift\app_pins.h:6
- #define BOARD_U1_BUTTON     XMC_GPIO_PORT0, 2
+ #define BOARD_U1_BUTTON     XMC_GPIO_PORT0, 5
  (PIN_NUMBER_MISMATCH：XMC_GPIO_PORT0, 2 -> XMC_GPIO_PORT0, 5（原理图 U1.3））

共 2 处待改。加 --apply 才会写回文件。
[exit 3]
```

```
$ python -m pincontract fix fixtures/case5-stm32f103.json --firmware fixtures/firmware/silabs-sl-drift --rules fixtures/pin-rules.json
--- fixtures\firmware\silabs-sl-drift\app_pins.h:5
- #define BOARD_U1_LED_CTRL   SL_GPIO_PORT_A_PIN(6)
+ #define BOARD_U1_LED_CTRL   SL_GPIO_PORT_A_PIN(5)
--- fixtures\firmware\silabs-sl-drift\app_pins.h:6
- #define BOARD_U1_BUTTON     SL_GPIO_PORT_B_PIN(2)
+ #define BOARD_U1_BUTTON     SL_GPIO_PORT_B_PIN(0)

共 2 处待改。加 --apply 才会写回文件。
[exit 3]
```

`XMC_GPIO_PORT0, 6` 不能压成 `P0.4` 字面量（那不是 XMC 的写法），`SL_GPIO_PORT_A_PIN(6)` 不能压成
`PA5`（宏调用一没了，SDK 的 `sl_gpio_set_pin()` 收不到）。`fix` 只改数字部分，形态原样保留。

### 回归测试

`tests/test_round25_dialects6.py` 12 条：

| 组 | 覆盖 |
|---|---|
| `XmcPairTest` | 归一成 `P0.4`；容忍空格（`PORT15,12`）；不补零；fixture 对 case7 无差异 |
| `SilabsSlTest` | `SL_GPIO_PORT_A_PIN(5)` → `PA5`；括号内空格；两位脚号；fixture 对 case5 无差异 |
| `PortAliasTest` | 整对撤下且 note 说清别名与跨文件；不报「应写 PA5」；0 宏提示说「端口别名」；字母口不当别名；AVR 裸端口保住自己的理由；`GPIO_NUM_3` 不被当端口 |

### 一处刻意不做

不做跨文件宏展开。把 `CYBSP_LED_PORT` 追到 `#define CYBSP_LED_PORT GPIOA` 在技术上可行，
但要在整个工程目录里建宏索引、处理 `#if` 分支与 include 顺序——那是编译器干的活，做半套
会在分支切换的工程上报错位的端口。认不出就整对撤下并说清原因，比猜一个准。

## C22 规则缺口与高位端口（瑞萨 RA 端口 10–15）

评审报告的第一条是「未解析脚被物理脚号兜底，fix 会改坏代码」。这一节用瑞萨 RA 的端口 10
复现并验证修法，顺带补上端口 10–15 的规则缺口。

### 现象

原理图上 U1.10 的脚名是 P1004（端口 10、脚号 04），固件写：

```c
#define BOARD_U1_SENSOR_IRQ  7
```

P1004 归一成脚名之后，规则表里没有能覆盖它的 match.pinName（renesas-ra-p 原来只写
^P(\d)(\d{2})$，只管端口 0–9）。旧版 _expected_value 在 firmwarePin 为空时**退回物理脚号**，
于是 check 报：

```
[ERROR] PIN_NUMBER_MISMATCH ... 应写 10，固件写的是 7
```

fix --apply 照着改成 10，改完复验还是错，代码已经被破坏。规则缺口不是「不知道对错」，
而是被工具当成了「知道对错」。

### 修法

| 位置 | 改动 |
|---|---|
| lint.py 的 _expected_value | firmwarePin 为空时返回 None，不再退回物理脚号 |
| lint.py 的 check | 三分支：精确映射给 PIN_NUMBER_MISMATCH（带 expected）；推测映射（前缀简写命中）仍报 error 但 expected=None；规则缺口报新码 FIRMWARE_PIN_UNRESOLVED（warn、expected=None） |
| fix.py | 只认 c.expected 非空才改，两类新情况自动跳过 |
| lint.py 新增 _RA_NAME | ^P(\d{1,2})(\d{2})$，P004 / P100 / P1004 / P1515 都能认 |
| pin-rules.json 的 renesas-ra-p | ^P(\d)(\d{2})$ → ^P(\d{1,2})(\d{2})$，端口 10–15 归进同一条规则 |
| roles.py 的 _GPIO_NAME_RE | 加 P\d{3,4}，RA 的空脚才认得出是 IO 而不是 unknown |

### 真实输出

规则缺口（fixtures/case12-renesas-rule-gap.json：U1.10 的脚名是 SIG7，任何规则都不覆盖）：

```
$ python -m pincontract check fixtures/case12-renesas-rule-gap.json --firmware fixtures/firmware/renesas-port10
扫了 1 个引脚宏，发现 6 条差异
  [WARN ] FIRMWARE_PIN_UNRESOLVED    app_pins.h:2   BOARD_U1_SENSOR_IRQ=7 指向网络 SENSOR_IRQ，
         但规则表里没有把 U1.10（脚名 SIG7）换算成固件引脚号的规则，无法判断 7 对不对
          -> 在 pin-rules.json 的 familyRules 里补一条覆盖该脚名的 match.pinName 规则；补上之前本条不做自动修复
  ...（另有 5 条 SIGNAL_MISSING_IN_FIRMWARE info）
[exit 0]
```

同一份工程跑 fix：

```
$ python -m pincontract fix fixtures/case12-renesas-rule-gap.json --firmware fixtures/firmware/renesas-port10
没有可自动修的引脚号；剩下的差异需要人判断（网络名/角色问题）
[exit 0]
```

补上端口 10 的规则之后（fixtures/case11-renesas-ra6m-port10.json，同一份固件）：

```
$ python -m pincontract check fixtures/case11-renesas-ra6m-port10.json --firmware fixtures/firmware/renesas-port10
扫了 1 个引脚宏，发现 6 条差异
  [ERROR] PIN_NUMBER_MISMATCH  app_pins.h:2  BOARD_U1_SENSOR_IRQ 指向网络 SENSOR_IRQ，
         原理图上该网络挂在 U1.10（脚名 P1004，应写 P1004），固件写的是 7
          -> 把 BOARD_U1_SENSOR_IRQ 改成 P1004
  ...（另有 5 条 info）
[exit 2]
```

```
$ python -m pincontract fix fixtures/case11-renesas-ra6m-port10.json --firmware fixtures/firmware/renesas-port10
--- fixtures\firmware\renesas-port10\app_pins.h:2
- #define BOARD_U1_SENSOR_IRQ  7
+ #define BOARD_U1_SENSOR_IRQ  "P1004"
  (PIN_NUMBER_MISMATCH：7 -> "P1004"（原理图 U1.10））

共 1 处待改。加 --apply 才会写回文件。
[exit 3]
```

写对的时候不报（fixtures/firmware/renesas-port10-fsp，固件用 FSP 的两位定长宏
BSP_IO_PORT_10_PIN_04）：

```
$ python -m pincontract check fixtures/case11-renesas-ra6m-port10.json --firmware fixtures/firmware/renesas-port10-fsp
扫了 1 个引脚宏，发现 5 条差异
  ...（只有 5 条 SIGNAL_MISSING_IN_FIRMWARE info，没有 PIN_NUMBER_MISMATCH）
[exit 0]
```

### 两处非显然判断

- **"P1004" 带引号是既有设计，不是这一轮的 bug**。fix 与 gen 对非数字脚名一律落成字符串
  字面量：P1004 这个标识符在固件里不保证有定义（要 FSP 头文件），写字符串至少能编过。
  要比数值请用同一行生成的 _PIN 宏，或直接用 gen 出的头文件。
- **推测映射（前缀简写）不降级成 warn**。#define LED 1 在只有一条 LED_CTRL 网络时会命中简写，
  这确实可能是真漂移，所以仍报 PIN_NUMBER_MISMATCH error（不能变绿），但 expected=None，
  fix 不动手——宏名叫 LED 的也可能是「LED 开关状态」这种配置宏，只凭前缀判断不了。

### 回归测试

tests/test_round26_safety.py 里 RuleGapTest 与 ShorthandTest 共 7 条，覆盖规则缺口不猜脚号、
fix.plan 返回空、case11 端口 10/15 归一、写对时零差异、泛名宏不给 expected。

## C23 条件编译的真实写法（#elif 链 / 嵌套 / 撤下重定义 / 常量写法）

现场的条件编译不是只有 `#if 0` 与 `#if BOARD_REV == 1` 两种。这一节把
「求值器算错一支就报成接错线」的四种写法各钉一条命令。

fixture：`fixtures/firmware/esp32s3-condchain/app_pins.h`，一份文件里混排：
`#if defined(HW_REV) && HW_REV >= 3` 起头的三支 `#elif` 加 `#else` 兜底、
功能开关里再套版本判断的两层嵌套、`#ifndef` 给的构建系统默认值、
条件块里先 `#undef` 再重定义。默认值下与 case1 原理图完全一致。

```
$ python -m pincontract check fixtures/case1-esp32s3-clean.json --firmware fixtures/firmware/esp32s3-condchain
扫了 4 个引脚宏，发现 0 条差异
[exit 0]
```

`--define` 压过源码里的 `#ifndef` 默认值，走的是另一支：

```
$ python -m pincontract check fixtures/case1-esp32s3-clean.json --firmware fixtures/firmware/esp32s3-condchain --define HW_REV=2
扫了 4 个引脚宏，发现 2 条差异
  [ERROR] PIN_NUMBER_MISMATCH        app_pins.h:28            BOARD_U1_LED_CTRL 指向网络 LED_CTRL，原理图上该网络挂在 U1.4（脚名 IO4，应写 4），固件写的是 5
          -> 把 BOARD_U1_LED_CTRL 改成 4
  [ERROR] PIN_NUMBER_MISMATCH        app_pins.h:40            BOARD_U1_BUTTON 指向网络 BUTTON，原理图上该网络挂在 U1.5（脚名 IO5，应写 5），固件写的是 4
          -> 把 BOARD_U1_BUTTON 改成 5
[exit 2]
```

`--define HW_REV=1` 同样退 2（LED 落在 IO3）。`--define FEATURE_LEVEL=1` 仍退 0——
功能开关那一支改的只是分支走向，最终值没变。

### 这一轮修掉的两个静默错误

- **`#elif` 链命中第一支后 `#else` 还生效**。原来只判「这一层当前是不是 on」，
  没有「这一层已经有一支命中过」的记忆，于是 `#if/#elif/#elif/#else` 里
  同一宏被两条分支各定义一次，报出来是 `FIRMWARE_PIN_DUPLICATE` 加一条
  `PIN_NUMBER_MISMATCH`——看着像板上真接错了线。现在每层多记一个 `taken`。
- **`#if 0x0200 > 0x0100` 求不出**。`0x0200` 被标识符正则当成 `x0200`，
  `1U` / `0x0200UL` 的后缀让 `eval` 直接抛。现在先把整数常量（十六进制 /
  二进制 / 八进制 / 十进制 + `uUlL` 后缀）归成十进制再替换标识符。
  顺带把 `/` 换成 `//`：C 的 `7/2` 是 3，Python 的是 3.5。

### 回归测试

`tests/test_round31_conds.py` 21 条：LiteralTest（十六进制、后缀、八进制、
整除、未知标识符仍三态）、ElifChainTest（只留命中支、`#else` 不重复生效、
全不命中走 else、第一支求不出时两支都留且标条件定义、外层 off 内层整块跳过）、
NestedAndUndefTest（两层嵌套、撤下后重定义留最后一条、死分支里的 `#undef` 是 no-op）、
CondChainFixtureTest（fixture 四种 `--define` 组合 + 三条端到端退出码）。

## C24 载板排针侧契约（板上没有主控时，契约给谁）

C7 已经把「这块板没有 MCU」写成正确结论：`gen` 报 `NO_CONTROLLER` 然后什么都不产出，
不猜、不兜底。但扩展板、传感器载板、屏幕转接板这类东西真实存在，交付物也确实存在——
它不是「固件引脚定义」，而是**排针接线契约**：哪只排针脚走哪根网络、这根网络归外部主控
驱动还是板内自足、板内又挂着什么负载。

`header` 子命令就是这条路径。fixture 用 `demo/snapshot-3page-pcb.json`（三页真实扩展板，
46 器件 32 网络，真机抓取入库，见 C7）。

```
$ python -m pincontract header demo/snapshot-3page-pcb.json -o out/board_header.h --markdown out/排针接线表.md
排针 10｜脚位 80｜对外信号 22｜可达 22｜板内自足 2｜错误 0｜警告 0
  头文件 237 行
[exit 0]
```

10 个排针是 U1/U2（`HDR-TH_22P-P2.54-V-F` 的 2×22）+ J1/J2/J3/J4/J6/J7/J12/J13，
80 个脚位，22 根对外信号全部能在排针上摸到，板内自足 2 根（`KEY`、`SW_NODE`）。
U1 逐脚：`4 LIGHT_AO` / `5 I2S_BCLK` / `11 LED_DIN` / `20 LCD_RST` / `21 5V` / `22 GND`。

只关心一排时用 `--port`：

```
$ python -m pincontract header demo/snapshot-3page-pcb.json --port U1 -o out/u1.h
排针 1｜脚位 22｜对外信号 14｜可达 14｜板内自足 2｜错误 0｜警告 0
[exit 0]
```

位号写错必须响亮地失败，而不是给一份空头文件：

```
$ python -m pincontract header demo/snapshot-3page-pcb.json --port ZZ9 -o out/zz.h
排针 0｜脚位 0｜对外信号 0｜可达 0｜板内自足 2｜错误 1｜警告 0
  ERROR HEADER_NOT_FOUND ZZ9: 快照里没有找到对外排针/连接器（位号 ZZ9），排针契约无从生成
[exit 2]
```

只选了电源排针（J12：BAT / 空 / GND）时给 warn 而不是装作有信号：

```
$ python -m pincontract header demo/snapshot-3page-pcb.json --port J12 -o out/j12.h
排针 1｜脚位 3｜对外信号 0｜可达 0｜板内自足 2｜错误 0｜警告 1
  WARN  HEADER_NO_SIGNAL J12: 排针上只有电源和地，一个信号网络都没有，这大概率是电源排针而不是信号接口
[exit 0]
```

### 三个不肯让步的判断

**宏值是字符串，不是数字。** `#define BOARD_U1_PIN04 "LIGHT_AO"` 而不是 `... 4`。
排针脚号和主控 GPIO 编号毫无关系，写成数字一定会被人当引脚号用。测试里有一条防回归断言
锁住这点：所有 `BOARD_<PORT>_PIN` 宏的值必须以双引号开头。

**排针靠封装识别，不靠位号前缀。** 那块板的 U1/U2 是排针，位号是 U 不是 J。判据是
「非器件类型 + 有脚 + 封装命中 `HDR-`/`CONN-TH`/`PZ254`/JST/XH/PH + 脚名全数字」，
位号前缀 `J/CN/CON` 只是补充证据。同时 `TF-SMD` / `MICRO-SD` 这类卡座封装先排除——
MicroSD 卡座是板载外设接口，不是对外排针（`J9` 因此不在 10 个排针里）。

**板内自足按全板判，不按这次选的排针判。** `--port U1` 时 J2/J3/J4 仍然是排针，
不能因为它们没被选中就掉进「板内负载」那一列；`DS_DQ` 挂在 U1.8 与 J6.3 上，只选 U1
时它仍然是对外信号（经 J6 出去），不会因为 U1 之外还有落点就降级成板内自足。
这条口径由 `test_other_headers_are_not_loads` 与 `test_internal_is_board_wide_not_selection_wide` 锁住。

### 顺带修掉的一处分类错误

`_RAIL_RE` 原来只认 `5V` / `3V3` 这种「数字+V」，真实板上 `5V_IN` 和 `BAT` 被当成信号网络
（`5V_IN` 出现在对外信号表里，`BAT` 判 signal 还挂在 U3/U8 上）。补成
`[+-]?\d+(?:\.\d+)?V\d*(?:_[A-Z0-9]+)*[A-Z]?` 加一条 `|BAT` 之后，两者正确归为电源轨，
板内自足清单从 3 条（含 `5V_USB`）降到 2 条。

### 回归测试

`tests/test_round26_header.py` 21 条：HeaderPortDetection（U1/U2 靠封装识别、J 系列排针、
J9 卡座排除、U3/U8/U9/U10/U11/D1/J5 不被误判）、HeaderContractBuild（10 排针 80 脚位、
U1 逐脚网络与角色、方向来自规则表、落点跨排针、负载记录、板内自足集合）、
HeaderPortFilter（`--port` 过滤、未知位号报 `HEADER_NOT_FOUND`、未选中的排针不算负载、
板内自足按全板判）、HeaderRendering（宏形态、不得编造固件引脚号、Markdown 表头、
JSON roundtrip）。


## C25 公开工程语料：一块别人画的板 + 一块脚本生成的小车板

2026-12-15 从 GitHub 公开仓库抓的两份真实工程（Apache-2.0 / MIT，仅作回归夹具）：

| 快照 | 来源 | 页数 | 器件 | 网络 | 主控 | gen 摘要 |
|---|---|---|---|---|---|---|
| `demo/corpus/snapshot-cybertrack-a1.json` | miclle/cybertrack（CyberTrack-A1，Apache-2.0，commit 14d9c64） | 6 | 119 | 79 | U1 ESP32-S3-WROOM-1-N16R8 | 主控 1｜可分配 23｜信号 30｜错误 0｜警告 5｜未解析 1 |
| `demo/corpus/snapshot-maze-car.json` | NewbieXvwu/maze-car（MIT，commit 见仓库） | 1 | 12 | 27 | U1 EA_AGENT__ESP32_S3_MOD | 主控 1｜可分配 19｜信号 19｜错误 0｜警告 0｜未解析 0 |

两份都用 `easyeda capture --all-pages --with-pcb` 从嘉立创EDA 4.1.123 + CLI 1.25.2 现场抓取，网络成员来自真实网表。

```
$ python -m pincontract gen demo/corpus/snapshot-cybertrack-a1.json -o out/ct.h
主控 1｜可分配脚 23｜信号 30｜错误 0｜警告 5｜未解析 1
已写出 out/ct.h
  头文件 129 行

$ python -m pincontract check demo/corpus/snapshot-cybertrack-a1.json --firmware out/ct.h
扫了 34 个引脚宏，发现 0 条差异
```

CyberTrack 还跑了一遍 `compare_pcb`：0 条冲突（板上网络与原理图一致），测试 `tests/test_real_corpus.py` 把这个数字锁死。

### 边界：gps_tracker 被拒收

`Enter-tainer/gps_tracker`（Apache-2.0，NRF52840 GPS tracker，5 页）抓取时停在
「位号 C2 在不同图页对应两个 primitiveId」——工具没有静默二选一，拒绝合并并给出改位号的提示。
这是预期行为，不把它塞进语料库。

### maze-car：PCB 未导入网表时如实记录

`NewbieXvwu/maze-car`（MIT，第九届长安大学迷宫智能小车大赛参赛车，ESP32-S3 + TB6612 + 3×VL53L0X + MPU6050）只有 1 页 12 器件 27 网络，全是模块级器件（`EA_AGENT__*`，由仓库 layout.py 生成 EDA 工程）。它的 PCB 焊盘上没有任何网络——板未导入网表，工具把 `pcb.available=false` 与原因写进快照笔记，不假装有 PCB 对账；gen 仍正常出 19 个可分配脚 / 19 根信号的头文件（86 行）。

### 本地验证不入库：yuj-core（GPL-3.0）

`KongGeJian/yuj`（GPL-3.0，3 页 158 器件 137 网络，U1 ESP32-S3-WROOM-1-N16R8）在本机抓取并跑通：
主控 1｜可分配 25｜信号 34｜错误 0｜警告 4（IO15/IO16/IO26/IO27 保留脚被当信号用）｜未解析 0。
PCB 对账报 3 条 member mismatch：板上缺 LED1（引脚 1/3/4）与 C3（1/2）。因为源仓库是 GPL-3.0、与本仓库 MIT 不兼容，**快照只留在本机验证，不进 demo/corpus/**。

### 已移除：Robot（源仓库无显式许可证）

`UnCrash-ORG/esp32_s3_central_control` 抓取时 2 页 80 器件 63 网络、U2 ESP32-S3-WROOM-1U-N4，
曾作为第三份语料进过 `demo/corpus/`（6c86e53）。2026-12-15 复核发现源仓库 `license=None`、根目录无
LICENSE 文件、README 也无许可声明——公开可见不等于获得再分发授权，快照与对应 `RobotCorpusTest`
已移除，只在本机保留验证副本。该板 PCB 比原理图旧的 15 条 error（10 条网络板上缺 + 5 条成员不一致）
也随快照一起撤出，不再作为回归断言。

## C26 契约兼容性 / 引脚规划 / ERC-lite（v0.29.0 引入，v0.30.0 补宏面与 --strict）

### compat：两份契约比出 SemVer 结论

```text
$ python -m pincontract gen fixtures/case1-esp32s3-clean.json --json out/r35/old.json -o out/r35/old.h
$ python -m pincontract gen fixtures/case2-esp32s3-repin.json --json out/r35/new.json -o out/r35/new.h
$ python -m pincontract compat out/r35/old.json out/r35/new.json
# 契约兼容性报告
- 旧契约：case1-esp32s3-clean / ...
- 新契约：case2-esp32s3-repin / ...
- 结论：**BREAKING**；SemVer 建议递增 **major**
- 宏数量：旧 18 → 新 18；变更共 3 处（breaking 2 / additive 1）
| breaking | MACRO_REBOUND | `BOARD_U1_LED_CTRL` | 宏换了脚：U1.4 → U1.7 |
| breaking | MACRO_RENAMED | `BOARD_U1_SPARE_IO7` | 改名为 BOARD_U1_LED_CTRL |
| additive | MACRO_ADDED | `BOARD_U1_SPARE_IO4` | 新增宏 |
[exit 2]
```

判定规则：宏被删 / 改名 / 换脚 / 值类型变（数字 ↔ 字符串）→ BREAKING；只新增 → ADDITIVE；宏面完全一致 → PATCH。
`--fail-on breaking`（默认）命中 BREAKING 返回 2，`--fail-on additive` 连 ADDITIVE 也返回 2，`--fail-on any` 有任何变更就返回 2。
`--current-version 1.4.2` 时报告会写出建议的下一个版本号。

### plan：从 spare 脚里按需求挑脚，每条写理由

```text
$ python -m pincontract plan fixtures/case1-esp32s3-clean.json --need "LED:2,I2C"
- 需求：LED×2、I2C×1
- 结果：分配 4/4 只；当前空闲脚 14 只；排除 14 只
| LED | 1 | U1 | 6 | IO6 | 6 | BOARD_U1_SPARE_IO6 | 当前空闲（spare）... |
| LED | 2 | U1 | 7 | IO7 | 7 | BOARD_U1_SPARE_IO7 | ... |
| I2C | 1 第 1 路 | U1 | 10 | IO10 | 10 | BOARD_U1_SPARE_IO10 | ... |
| I2C | 2 第 1 路 | U1 | 11 | IO11 | 11 | BOARD_U1_SPARE_IO11 | ... |
# 排除理由（节选）
| U1 | 1 | GND | 网络 GND 是地 | ground |
| U1 | 2 | 3V3 | 网络 +3V3 是电源轨 | power |
| U1 | 4 | IO4 | 已接信号：LED_CTRL | in_use |
| U1 | 19 | IO19 | ESP32-S3/S2 默认 USB D-/D+ | reserved |
[exit 0]
```

I2C 一路按 2 脚算（SCL/SDA 都要落），SPI 4 脚、UART 2 脚、LED/KEY/ADC/PWM 各 1 脚。
优先挑带 ADC/触摸等特殊功能的脚（排后面）、同分按脚号数字序。只从 spare 脚里挑，保留脚不碰。

### erc：不依赖规则表家族的 ERC-lite

```text
$ python -m pincontract erc fixtures/case1-esp32s3-clean.json
- 快照：case1-esp32s3-clean / 整张原理图
- 结果：error 0 / warn 2 / 合计 2
| warn | ERC_I2C_NO_PULLUP | I2C_SCL | I2C 网络上没有找到上拉到正电源轨的电阻... |
| warn | ERC_I2C_NO_PULLUP | I2C_SDA | ... |
[exit 0]
```

四条规则：ERC_LED_NO_RESISTOR（LED 两端网络都没串联电阻）、ERC_I2C_NO_PULLUP（I2C 网无到正轨的上拉）、
ERC_KEY_NO_PULL（按键网络无上拉也无下拉）、ERC_RAIL_VOLTAGE_MISMATCH（器件电源脚标称电压 vs 网络名电压差 > 0.26V，error）。
有 error 返回 2，只 warn 返回 0。四条都按网表成员与拓扑判，换芯片也能查。

## C27 工程化加固：CI 瘦身、不变量测试、新模块覆盖率（v0.31.0）

> 注：下面测试输出为 v0.31.1 当前计数；v0.31.0 发版时为 996 条。

这一轮没加功能（v0.30.0 起冻结），只做让评审和 CI 信得过的工程化：

```text
$ python -m unittest discover -s tests
Ran 1012 tests in 29.1s
OK (skipped=4)

$ python tools/check_docs.py
实际收集到的单元测试：1012 条；诊断码：69 个；子命令：19 个；MCP 工具：9 个
文档计数与能力口径一致。

$ python tools/check_coverage.py out/cov.json
[OK] pincontract/compat.py: 93.0% (gate 90%)
[OK] pincontract/plan.py: 91.4% (gate 90%)
[OK] pincontract/erc.py: 96.3% (gate 90%)
新模块覆盖率全部达标
```

不变量测试 `tests/test_invariants.py`（9 条）盯三件容易退化的事：11 个可生成夹具 `gen → check` 恒 0 差异且可分配脚 > 0；`fix --apply` 连续两次第二次 0 改动；`compat(c,c)` 恒 PATCH、`plan` 分配两两不重叠且确定性。

修了一个真 BUG：`nrf-p` 规则原 family 写 `["nrf"]`，被 `_FAMILY_SPECIFIC` 的 `nrf → (nrf52, nrf53)` 排他让位，导致 nRF52840（case7）生成 0 个可分配脚、check 扫到 0 个宏。改成 `["nrf52","nrf53"]` 后 case7 可分配脚 4、check 0 差异。

## C28 复审四项缺陷修复（v0.31.1）

v0.31.0 后的外部复审提了四个真缺陷，全部落码并配回归 `tests/test_round34_review.py` 16 条：

```text
$ python -c "from pincontract.lint import _eval_cond; print(_eval_cond('if','-3/2 == -1',{}))"
True
# 同一入口对 9**9**9、1<<100000000 均返回求不出（None），不再卡死扫描

$ python -m pincontract erc demo/snapshot-3page-pcb.json
结果：error 0 / warn 2 / 合计 2
warn ERC_KEY_NO_PULL KEY
warn ERC_KEY_NO_PULL STOP_KEY
# 节点 SW_NODE 是电感 L1 的开关节点，不再误报

```

四条分别：

- `#if` 求值不再走 `eval`：表达式限长 1024，移位只许 0–64，AST 白名单里没有 `**`，`9**9**9` 秒回「求不出」而不是把扫描卡死。
- `/` 不再机械换 `//`：`_c_div` 按 C 向零截断，`-3/2 == -1`、`-3%2 == -1` 判真。
- SW 匹配要求后接数字或下划线，且网络恰为 `SW` 或有电感/磁珠/二极管/TVS 成员时跳过；真按键 `SW1` 仍报。
- plan 成组需求按整组分配：空闲脚不足一路时 0 分配并写明「只凑得出 N 路」，不再拆半组；`--strict` 时退出码 2。

