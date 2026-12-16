# pincontract · 固件-硬件引脚契约生成器

> 参赛作品 · 嘉立创EDA「AI驱动硬件开发工具生态热身赛」· 工具生态赛道

话题：#嘉立创EDA AI生态热身赛

[![CI](https://github.com/wdfdsyhb/pincontract/actions/workflows/pin-contract.yml/badge.svg)](https://github.com/wdfdsyhb/pincontract/actions/workflows/pin-contract.yml)
[![Python](https://img.shields.io/badge/python-3.10--3.13-blue)](https://www.python.org/)
[![Version](https://img.shields.io/badge/version-v0.31.1-green)](https://github.com/wdfdsyhb/pincontract/releases)
[![License](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

**解决什么问题**：板子改版把 LED 从 IO4 挪到 IO7，原理图改了，固件里那个 `4` 没人想起来改。代码能编译、能烧录、能跑，灯就是不亮。pincontract 从嘉立创EDA原理图生成固件头文件，再拿固件里的引脚宏反查回原理图，把两边的漂移当场报出来，并给出能直接执行的改法。零依赖、全程不联网、不需要 API key。

**三条命令跑通**：

```bash
python -m pincontract gen snapshot.json -o board_pins.h             # 1. 原理图快照 → 固件头文件
python -m pincontract check snapshot.json --firmware src            # 2. 固件里的宏反查原理图
python -m pincontract fix snapshot.json --firmware src --apply      # 3. 过期编号自动改对
```

**结果长这样**（真实的 `check` 输出）：

```
[ERROR] PIN_NUMBER_MISMATCH  app_pins.h:7
        BOARD_U1_LED_CTRL 指向网络 LED_CTRL，原理图上该网络挂在 U1.7
        （脚名 IO7，应写 7），固件写的是 4
        -> 把 BOARD_U1_LED_CTRL 改成原理图上的编号 7
```

17 秒看懂它干什么：改版把 LED 从一个脚挪到另一个脚，固件里旧编号被当场拦下，`fix` 一条命令改对——

![改版漂移被拦住，fix 一条命令改对](docs/images/highlight.gif)

生成出来的契约还可以开成一张可筛选的看板（按角色上色、支持深色、可打印）：

![HTML 看板](docs/images/dashboard.png)

## 目录

- [一、要解决的问题](#一要解决的问题)
- [二、怎么解](#二怎么解)
- [三、跑起来](#三跑起来)
- [四、接进真实的嘉立创EDA](#四接进真实的嘉立创eda)
- [五、日常怎么用：基线、改版影响、看板、边改边查](#五日常怎么用基线改版影响看板边改边查)
- [六、导到别的生态](#六导到别的生态)
- [七、三个测试案例](#七三个测试案例)
- [八、判据都带理由](#八判据都带理由)
- [九、接进 CI / pre-commit](#九接进-ci--pre-commit)
- [十、目标验收表](#十目标验收表)
- [十一、当前状态与边界](#十一当前状态与边界)
- [十二、演示视频](#十二演示视频)
- [十三、为什么值得做](#十三为什么值得做)
- [十三点五、契约兼容性、引脚规划与电气规则检查](#十三点五契约兼容性引脚规划与电气规则检查)
- [十四、快照历史、错误码百科与配套工具](#十四快照历史错误码百科与配套工具)

从画好的 EDA 原理图**反向生成**固件侧引脚定义头文件，再把固件里已有的引脚宏**正向反查**回原理图，抓出两边的漂移。

一句话说清它解决的事：**板子和代码之间那张靠 Excel 和聊天记录传递的引脚对照表，从此不靠人记。**

核心链路（采集 → 生成 → 校验 → 修复）**全程零模型**：不联网、不需要 API key、结果确定可复现。
大模型只用于 `explain` 这一个可选子命令，把冲突报告翻译成给人看的解释——没有 key 时走
`--offline` 离线模板，同样能用。这符合工具赛道的定位：模型是增强能力，不是运行前提。

---

## 一、要解决的问题

嵌入式项目里，同一只引脚存在三份定义，分别由三个人维护：

| 在哪 | 谁维护 | 形式 |
|---|---|---|
| 原理图 | 硬件 | EDA 符号上的脚名（IO4 / PA5） |
| 固件头文件 | 软件 | `#define LED_PIN 4` |
| 口头/文档 | 谁记得问谁 | 群里一句话、导出的 Excel |

打样改版时，硬件把 LED 从 IO4 挪到 IO7，原理图改了；固件里那个 `4` 没人想起来改。板子回来灯不亮，软硬件互相怀疑，最后发现是引脚表过期。一次打样几百块，一周时间。

这类错误有个特点：**代码能编译、能烧录、能跑，只是不对。** 编译器和 IDE 都不会提醒你。

## 二、怎么解

```
原理图（嘉立创EDA）
   │  easyeda sch read —— 每只脚都带权威网表
   ▼
snapshot.json
   │  pincontract gen
   ▼
board_pins.h        ← 固件直接 include，带溯源信息
   │  固件开发中……
   │  pincontract check
   ▲
原理图改版 ─────────┘  报出「哪个宏的编号过期了、应该改成几」
```

双向都有用：

- **正向 gen**：不再手抄引脚表，生成的头文件里每只脚都注明来自哪张图的哪只脚、用了哪条推导规则。
- **反向 check**：固件里早就写好的宏，拿去对原理图。这是真实团队的状态——代码先于这次改版存在，只能反着查。
- **修复 fix**：编号能确定的就地改对（默认只打印 diff，`--apply` 才落盘）。
- **改版 diff**：`pincontract diff 旧快照.json 新快照.json` 列出两次改版之间逐脚网络变更，回答"这次到底动了哪根线"。
- **三层校验 check**：`pincontract capture --with-pcb` 抓 PCB 实测网络后，check 会多一跳图↔板对账（板缺网/成员不一致/板上多网），抓出"原理图对了、PCB 没导全"的真机事故。
- **STM32 HAL**：`gen --family stm32 --hal stm32_hal.h` 额外输出 `BOARD_XXX_PORT GPIOA` / `BOARD_XXX_PIN GPIO_PIN_5` 风格宏；SWD/复位保留脚自动注释不生成。
- **离线解释**：`explain --offline` 不联网也能按固定模板解释每条冲突，评委没有 API key 时兜底。

### 几个不肯妥协的设计

**不猜编号。** 原理图里没有"固件 GPIO 编号"这个东西，只有符号脚名（`IO4`、`PA5`）。编号一律由 `pin-rules.json` 里的显式规则推导，每条规则带 `evidence` 字段说明依据。推不出来就进 `unresolved` 列表，留空等人填——而不是填个 0 让它看起来像有答案。

**网表静音不算设计结论。** `netlistAvailable=false` 时所有脚的 net 都是 null、floatingPins 是全集。这时候生成的"契约"会把整块板说成没接任何东西。工具直接抛 `NETLIST_MUTED` 退出，不产出。

**空脚不是禁改脚。** 没接网络的普通 IO 归为 `spare`（可用但本版空着），不是 `locked`。把可用资源说成禁止动的，固件工程师会直接不信这个工具。

**锁定脚要区分噪音。** EN / BOOT / USB D± 这类固定功能脚本来就不会有固件宏，不该报"信号缺失"；但如果固件真的把 EN 当普通 IO 驱动，就必须报。

## 三、跑起来

零依赖，只要 Python 3.10+（用了 `X | None` 类型写法）。不联网、不装包。

```bash
git clone <本仓库>
cd pincontract

# 一键演示六幕：生成 → 校验 → 改版报错 → 修复回归 → 改版影响 → 看板
python demo.py

# 单元测试（1012 条），纯标准库，不需要装 pytest）
python -m unittest discover -s tests -v

# 一键验收自检：真跑所有案例 + 单元测试 + 立项自证，出两份报告
python -m pincontract selfcheck --with-tests --with-evidence -o out/selfcheck.md

# 单独看立项自证（报名目标逐条对照实现与真跑证据）
python -m pincontract evidence -o docs/AI-EVIDENCE.md

# 也可以装成命令用（可选）
pip install .
pincontract --version
```

装成命令之后，`capture` 也在包里（不用再去仓库根找那个脚本）：

```bash
pincontract capture --health                      # 链路检查
pincontract capture --project 我的工程 --out snapshot.json --header board_pins.h
```

`selfcheck` 与 `evidence` 例外——它们核对的是仓库内 `fixtures/` 与 `docs/`，
只能在仓库根跑；在别处会直接说清是位置不对，不会装作工具坏了。
仓库外要验能力，用 `gen` / `check` / `fix` / `impact` / `rules` / `capture`。

### 首次上手：一条命令铺好配置

```bash
cd 你的固件工程
pincontract init --firmware src          # 写出 .pincontract.json + pin-rules.json
pincontract check snapshot.json          # 不用再带 --firmware/--prefix/--rules
```

`.pincontract.json` 里能放 `prefix` / `rules` / `firmware` / `controller` /
`baseline` / `exclude` / `define`，从当前目录往上逐级找最近的一份。
相对路径按**配置文件所在目录**解析（不是当前目录），所以在子目录里跑也不会找不到规则表。
**命令行永远压过配置**：带了 `--prefix` 就只认命令行的，不会被配置里的值覆盖。

`demo.py` 的输出（真实运行，非样例）：

```
第 1 幕  从原理图生成固件头文件
$ -m pincontract gen case1-esp32s3-clean.json -o .../board_pins.h
   #define BOARD_U1_LED_CTRL 4
   #define BOARD_U1_BUTTON 5
   #define BOARD_U1_I2C_SDA 8

第 2 幕  固件守卫：现有固件对得上原理图
扫了 5 个引脚宏，发现 0 条差异           退出码 0

第 3 幕  硬件改版：LED 从 IO4 挪到 IO7，固件没跟上
[ERROR] PIN_NUMBER_MISMATCH  app_pins.h:7
        BOARD_U1_LED_CTRL 指向网络 LED_CTRL，原理图上该网络挂在 U1.7
        （脚名 IO7，应写 7），固件写的是 4
        -> 把 BOARD_U1_LED_CTRL 改成原理图上的编号 7
                                        退出码 2

第 4 幕  按原理图改对固件，再校验一次
已改写 1 个文件（1 处）
复验：剩余 0 条 error
扫了 6 个引脚宏，发现 1 条差异   ← 剩下那条是 WARN（把 EN 脚当 GPIO 用），不拦 CI
```

后两幕（改版影响、看板）的输出：

```
第 5 幕  改版影响：这次改版要我改几行代码
改版影响：变更 2 条｜受影响宏 1 个｜可自动修 1 处｜新增冲突 1 条｜改版前已有 1 条
                                        退出码 2（只看这次改版引入的冲突）

第 6 幕  看板：一页 HTML 说清引脚、冲突与本次变更
看板: .../board.html（11287 字节，自包含无外链）

结论
  [✓] 生成头文件      [✓] 现有固件不误报   [✓] 改版后漂移被拦住
  [✓] 修复后回到干净  [✓] 改版影响只报新增 [✓] 看板自包含可离线打开
```

## 四、接进真实的嘉立创EDA

```bash
# 1. 检查链路（daemon 在跑 / 连接器已连 / 工程已打开）
python -m pincontract capture --health

# 2. 抓快照并直接生成头文件
python -m pincontract capture --project 我的工程 --out snapshot.json --header board_pins.h

# 多页工程一次抓全（逐页读后按网名求并集）
python -m pincontract capture --project 我的工程 --all-pages --out snapshot.json --header board_pins.h

# 3. 不确定主控位号时先看候选
python -m pincontract gen snapshot.json --list-controllers
```

`pincontract capture` 调的是官方 `easyeda sch read`，那一步返回的每只脚都带 JSON 权威网表（来自官方制造网表，与 `sch check` 同源，不是几何推断）。链路没通就退出，不生成任何东西。

本机 CLI 路径与官方命令不同名：官方文档写 `lceda-pro doctor`，实际命令是
`easyeda health`（本仓库按 CLI v1.25.2 / EDA 4.1.123 验证）。两者查的是同一条链路
（daemon / 连接器 / 工程窗口），`pincontract capture --health` 内部调的就是它。

链路前提四条，缺一条都会拦在第一步：daemon 在跑、扩展 Enabled、Config 页签勾了「允许外部交互」、EDA 里打开着工程。

### 载板/扩展板：板上没有主控时，契约给排针

扩展板、传感器载板、屏幕转接板这类东西，板上根本没有 MCU。它们交付的本质不是「固件引脚定义」，而是**排针接线契约**——哪只排针脚走什么网络、这个网络归外部主控驱动还是板内自足、板内挂着什么负载。

这种情况 `gen` 会报 `NO_CONTROLLER` 然后什么都不产出，这是对的（不能编造主控）。但也不能就此收工：

```bash
# 抓快照（同上），然后走排针侧契约
python -m pincontract header snapshot.json -o board_header.h --markdown 排针接线表.md --json header.json

# 只关心某一排（位号不唯一时用）
python -m pincontract header snapshot.json --port U1 -o u1_header.h
```

输出三样东西：

| 产物 | 内容 | 给谁 |
|---|---|---|
| `board_header.h` | `#define BOARD_U1_PIN04 "LIGHT_AO"` / `BOARD_NET_I2C_SCL_DIR BIDIR` / `BOARD_NET_I2C_SCL_ON "J13.4,U2.5"` | 外部主控侧的固件，按名字接线，不按脚号 |
| `排针接线表.md` | 对外网络表（网络/方向/排针落点/板内负载）+ 每个排针一张脚位表 | 焊接、调试、写说明书的人 |
| `header.json` | schemaVersion 1 的完整结构，可 diff、可入库 | 自动化、评审 |

三个设计决定：

**宏值是字符串，不是数字。** `#define BOARD_U1_PIN04 "LIGHT_AO"` 而不是 `... 4`。因为排针脚号跟主控 GPIO 编号毫无关系，写成数字一定会被人当引脚号用。测试里有一条防回归断言锁住这点：所有 `BOARD_<PORT>_PIN` 宏的值必须以双引号开头。

**排针靠封装识别，不靠位号前缀。** 那块扩展板的 U1/U2 是 `HDR-TH_22P-P2.54-V-F` 封装的两排 2×22 排针，位号是 U 不是 J。判据是「非器件类型 + 有脚 + 封装命中 HDR-/CONN-TH/PZ254/JST/XH/PH 这类特征 + 脚名全数字」，位号前缀 `J/CN/CON` 只是补充证据。同时 `TF-SMD` / `MICRO-SD` 这类卡座封装先排除——MicroSD 卡座是板载外设接口，不是对外排针。

**「板内自足」要单独列。** 有些信号网络两端都在板上（比如按键的 `KEY` 和 `SW_NODE`），外部主控根本碰不到。把它们混进「对外信号」会让接线表变长且误导。`header` 把它们放进 `internal` 单独一节，对外网络表里不出现。

真机实测（三页 ESP32-S3 扩展板，46 器件 32 网络）：

```
排针 10｜脚位 80｜对外信号 22｜可达 22｜板内自足 2｜错误 0｜警告 0
```

10 个排针 = U1/U2（2×22）+ J1/J2/J3/J4/J6/J7/J12/J13，80 个脚位，22 根对外信号全部有排针落点，板内自足 2 根（KEY、SW_NODE）。U1 逐脚：`4 LIGHT_AO` / `5 I2S_BCLK` / `11 LED_DIN` / `20 LCD_RST` / `21 5V` / `22 GND`。


## 五、日常怎么用：基线、改版影响、看板、边改边查

老工程接入、固件跟着改版走、结果给人看、改固件时少敲命令——这四件事各有专门的开关。

```bash
# 1. 老工程第一次接入：先签收历史，之后只报新增
python -m pincontract check snapshot.json --firmware src/ --write-baseline .pincontract-baseline.json
python -m pincontract check snapshot.json --firmware src/ --baseline .pincontract-baseline.json

# 2. 改版之后：这次要我改几行代码
python -m pincontract impact old.json new.json --firmware src/ --markdown impact.md

# 3. 给人看：一页自包含 HTML，离线可开
python -m pincontract gen snapshot.json -o board_pins.h --html board.html
```

基线只压历史，不隐藏现状：压掉的条数与其中 error 数照打，基线里已经修好、这次没再出现
的条目会被点名（stale），提示删掉。改版影响把"这次引入的"和"改版前就有的"分开列，
退出码只看这次引入的——改版前的老账不该卡住新改版。

看板是单文件：CSS 全内联，无 CDN、无字体、无 JS、无外链。评审或同事的机器没网也能开。

改固件时还有三件配套的：

```bash
# 4. 边改边看：保存即重跑，不用来回敲命令
python -m pincontract check snapshot.json --firmware src/ --watch

# 5. 不想让工具直接改文件：出补丁，自己 review 后再打
python -m pincontract fix snapshot.json --firmware src/ --patch fix.patch
git apply fix.patch        # 或 patch -p1 < fix.patch（a/ b/ 前缀就是 -p1）；想留后路就再配 --backup-dir bak/

# 6. 规则表自己也要体检：正则坏没坏、覆盖到几成、缺的能补什么
python -m pincontract rules --snapshot snapshot.json --init -o pin-rules.draft.json
```

`--watch` 是轮询不是文件系统事件：全项目坚持零依赖，装 watchdog 就多一个评委机器上可能没有的东西。`--patch` 出的是标准 unified diff，行尾的 CR 原样保留，CRLF 工程也能直接 `git apply`；
`--backup-dir` 先备份再写，写完还会把文件重读一遍逐行对账，写成功不等于改对。
`rules --init` 只补"脚名换算成编号"这一层，草案写进新文件、不动原表——自动生成的规则得人看一眼才进主干。

## 六、导到别的生态

生成物不止 C 头文件一种：

| 输出 | 开关 | 给谁用 |
|---|---|---|
| C 头文件 | `-o board_pins.h` | 多数裸机和 RTOS 工程 |
| PlatformIO 片段 | `--pio pio.ini` | `build_flags` 里的 `-D` 宏，宏名与头文件逐字一致 |
| STM32 HAL | `--family stm32 --hal hal_pins.h` | `GPIOx` + `GPIO_PIN_n` 两行式 |
| Zephyr overlay | `--zephyr board.overlay` | devicetree 节点 + 别名，`gpio_pin_configure_dt()` 直接用 |
| Arduino 常量 | `--arduino pins_arduino.h` | `static const uint8_t PIN_X = n;` |
| 契约 JSON / Markdown / HTML | `--json` / `--markdown` / `--html` | 给脚本、给文档、给人看 |

导出这两家踩的是同一个坑：脚名解析不出来就写注释承认，不许猜。Zephyr 猜错端口编译能过但灯不亮，
比报错难查得多；Arduino 的引脚编号在 esp32 / stm32duino / nRF52 core 上含义不同，生成物头部明确
写了"这是芯片脚号，跨 core 前先核 variant.h"。

**设备树能回读**：固件侧把引脚写在 `.dts` / `.dtsi` / `.overlay` 里也一样能校验。
扫描器认性质名里带 `gpio` 的赋值（`cs-gpios = <&gpio0 13 GPIO_ACTIVE_HIGH>`），
控制器 `gpio0` 归一成裸编号、`gpioa` 归一成 `PA5`；中断/时钟/DMA 里的 `<...>`
不当引脚，控制器形态认不出就记 note 不猜。

设备树没有"宏名 = 网络名"的约定（宏名来自节点标签），所以对 dts 引脚只做脚位校验——
在不在原理图、角色能不能分配——不做宏名比对；它指向的脚挂在哪条网络，那条网络就算
已认领，不会同时再报「固件里没有对应宏」。

### 固件侧认哪几种写法

同一只脚，各家固件写得完全不一样。扫描器按下面的顺序认，认不出就进 `unparsed` 并给理由，
不猜：

| 写法 | 例子 | 归一成 |
|---|---|---|
| 预处理宏 | `#define LED_CTRL 4` | `4`（plain_int） |
| C 常量声明 | `const uint8_t LED_CTRL = 4;` / `constexpr int BTN = 5;` | `4` / `5` |
| 芯片名 | `GPIO4` / `IO4` / `GPIO_NUM_4` | `4` |
| 端口名 | `PA5` / `P1.02`（nRF） / `P1_2`（MSP430） | `PA5` / `P1.02` |
| AVR 寄存器名 | `PORTD2` / `PIND2` / `DDRB5`（不分大小写） | `PD2` / `PB5` |
| 8051 位声明 | `sbit LED = P1^0;`（Keil C51） | `P1.0`（`sbit_8051`） |
| nRF 映射函数 | `NRF_GPIO_PIN_MAP(0, 4)` / `NRF_PIN(0, 5)`（Zephyr） | `P0.4` / `P0.5`（`nrf_map`） |
| HAL / SPL / CubeMX 两行式 | `LED_PORT GPIOA` + `LED_PIN GPIO_Pin_5`；CubeMX 写 `LED_Pin` + `LED_GPIO_Port`；MCUXpresso 写 `LED_GPIO GPIOA` + `LED_PIN 5`；LL 库写 `LL_GPIO_PIN_5` | `PA5`（`stm32_hal_pair`） |
| Mbed | `PA_5` / `PB_0`（端口字母 + 下划线 + 脚号） | `PA5` / `PB0`（`mbed_pin`） |
| 瑞萨 FSP | `BSP_IO_PORT_00_PIN_04`（两位十进制端口 + 两位脚号） | `P004`（`renesas_bsp`） |
| TI SimpleLink 两半式 | `LED_PORT gpioPortA` + `LED_PIN 4` | `PA5`（`stm32_hal_pair`，原值 `gpioPortA + 4`） |
| EFM32 逗号式 | `#define LED gpioPortA, 5`（端口与脚号同一行） | `PA5`（`efm32_pair`） |
| PIC 位寻址 SFR | `LATBbits.LATB3` / `PORTAbits.RA2` / `PORTA.RA2`（XC8 与 XC16/XC32） | `RB3` / `RA2`（`pic_sfr`） |
| PIC 裸脚名 | `#define LED_PIN RB3`（与符号脚名同形） | `RB3`（`pic_bare`） |
| XMC（DAVE）逗号式 | `#define LED XMC_GPIO_PORT0, 4`（端口是数字） | `P0.4`（`xmc_pair`） |
| Silabs Gecko | `SL_GPIO_PORT_A_PIN(5)`（整只脚是一个宏调用） | `PA5`（`silabs_sl`） |
| 设备树 | `cs-gpios = <&gpio0 13 GPIO_ACTIVE_HIGH>` | `13` |

三条收窄，都是为了不把"不是引脚的东西"算成引脚——假红比漏收更伤人，用户会开始不信报告：

- **函数体内的常量不当引脚**。`const int i = 0;` 在循环里满地都是，收进来就是一片假冲突。
  目录扫描时记一条 note 说明跳过了，单文件扫描不啰嗦。
- **没有 `const` / `constexpr` / `static` 的变量不当引脚**，除非名字一眼是引脚
  （`ledPin` / `PIN_LED` / `BOARD_U1_I2C_SDA` 这类）。老 Arduino 的 `int ledPin = 13;` 就是这么救回来的。
- **裸端口不是脚**。`PORTB` / `PIND` 是整个 8 位口，不是第几只脚，进 `unparsed` 时理由写
  「是整只端口（8 只脚）不是单只脚」。`GPIOA` 同理——它只在 HAL 配对里当端口名用。
- **数字端口实例整对不收**。i.MX RT / LPC 的 BSP 写 `BOARD_X_GPIO GPIO1` + `BOARD_X_PIN 4U`，
  端口是 `GPIO1` 这种**实例编号**，不是字母口；原理图脚名是 `GPIO_AD_B0_04` / `PIO1_4`，
  本工具的规则表里没有这个家族，两半配不出脚名。不配也不能留着——`GPIO1` 会被当成引脚 1、
  `4U` 当成引脚 4，`check` 于是报「引脚 1 被两个网络占用」，一条凭空捏造的冲突。
  所以整对撤下，每个前缀只留一条说明：`BOARD_U1_LED_CTRL 端口是数字实例（GPIO1），
  本工具没有该家族的脚名规则，未当引脚扫描`。整个工程都这样时 `check` 退 1 并直说原因，
  不会让你去查路径。
- **端口是别名，整对也不收**。ModusToolbox 与各家 BSP 写 `BOARD_X_PORT CYBSP_LED_PORT` +
  `BOARD_X_PIN 5`，`CYBSP_LED_PORT` 的定义在别的文件里。本工具不做跨文件宏展开，认不出它是
  `GPIOA`，于是 `5` 被当成独立引脚，`check` 报「应写 PA5，固件写的是 5」——**照着改反而编不过**。
  同样整对撤下，说明写成 `端口是别名（CYBSP_LED_PORT），定义不在本文件里，本工具不做跨文件
  宏展开，未当引脚扫描`。三条排除要留着：字母口 `GPIOA`、AVR 裸端口 `PORTB`、以及名字碰巧
  以 `_GPIO` 结尾但值是脚号的 `APP_EN_AS_GPIO GPIO_NUM_3`，都不当别名。

AVR 那三个前缀（`PORT` 输出 / `PIN` 输入 / `DDR` 方向）指向同一只物理脚，所以归一化必须一致；
但 `fix` 改号时**保留原前缀**：把 `PORTD2` 改成 `PIND2` 等于把输出改成输入，那不是修编号，是改电路。
8051 的 `P1^0` 同理——`^` 是位寻址，改写成 `"P1.0"` 编译器直接报错，所以 `fix` 只换位号不换形态。

两行式的配对只在**同一文件同一前缀**里做：`LED_Pin` 配 `LED_GPIO_Port`、`LED_PIN` 配 `LED_PORT`，
长后缀先试（否则 `_GPIO_Port` 会被 `_Port` 抢先切成 `LED_GPIO`）。单边不猜——只有脚号不知道是哪个口，
猜一个比不认更糟。配上对之后 `fix` 分别改两半（`GPIO_PIN_6` → `GPIO_PIN_5`、`GPIOB` → `GPIOA`），
不会把整行替换成 `"PA5"`，那样 CubeMX 下次生成就覆盖掉了。

第三组写法（Mbed / 瑞萨 FSP / TI / EFM32）同样守「只换编号，不换写法」：`PA_4` → `PA_5` 保留下划线
（`PA5` 在 Mbed 里不是合法宏），`BSP_IO_PORT_01_PIN_04` → `BSP_IO_PORT_00_PIN_04` 保持两位定长，
`gpioPortB, 5` → `gpioPortA, 5` 保留逗号式，TI 的两半各改各的（端口换成 `gpioPortA`、脚号换成 `5`），
谁也不许被压成 `"PA5"` 字面量——那行是编译器要的指针常量，不是给人看的字符串。

第四组（XMC / Silabs）同理：`XMC_GPIO_PORT0, 6` → `XMC_GPIO_PORT0, 4` 保数字端口与逗号，
`SL_GPIO_PORT_A_PIN(6)` → `SL_GPIO_PORT_A_PIN(5)` 保住宏调用形态。XMC 的脚号去前导零
（`P0.04` 出 `XMC_GPIO_PORT0, 4`，不是 `PORT0, 04`），因为没人那么写。

### 给 Agent 用：MCP server（stdio，零依赖）

前面几条都是"人敲命令看输出"。但现在的活多半在 Agent 里干，Cursor / Claude Code / Codex / DSH
都是 MCP 客户端。让 Agent 去 shell 里调 CLI 再解析 stdout，输出格式一改就断，也没法把结构化的
引脚契约直接喂给模型。

`python -m pincontract mcp` 起一个 stdio 上的 MCP server，九个工具：

| 工具 | 干什么 | 对应 CLI |
|---|---|---|
| `pincontract_contract` | 快照 → 每个脚的角色、网络、可分配性、信号方向 | `gen --json` |
| `pincontract_gen` | 生成头文件 / 引脚表 / pio / HAL / Zephyr / Arduino，可直接写盘 | `gen` |
| `pincontract_check` | 固件宏回校原理图，返回逐条冲突（带 expected 字段） | `check --json` |
| `pincontract_diff` | 两份快照的改版变更清单 | `diff --json` |
| `pincontract_impact` | 两份快照的改版影响（新冲突与老账分开） | `impact` |
| `pincontract_fix` | 生成修复补丁；默认 dry-run，apply=true 才写回源码 | `fix` |
| `pincontract_plan` | 在空闲脚里按需求挑脚，写清理由与排除清单 | `plan` |
| `pincontract_compat` | 两份契约的兼容性结论与 SemVer 建议 | `compat` |
| `pincontract_errors` | 诊断码百科 | `errors` |

接进客户端（以 Claude Code / Codex 的 `mcpServers` 配置为例）：

```json
{
  "mcpServers": {
    "pincontract": {
      "command": "python",
      "args": ["-m", "pincontract", "mcp"]
    }
  }
}
```

自检不用装客户端：`python -m pincontract mcp --selftest` 跑一遍握手、列工具、调一个工具，
CI 里也跑这一条。

**协议只实现必要的那部分**，不引第三方 SDK——这个仓库从第一天起零依赖，装个 `mcp` 包会让
"pip install 完就能跑"这条承诺失效。stdio 传输的规则很短：一行一条 JSON-RPC 消息，stdout
只许写合法消息，日志一律走 stderr（`serve()` 里把 `sys.stdout` 临时接到 stderr，防止工具实现
里冒出一个 print 污染协议流）。

两处刻意的取舍：

- **工具级失败用 `isError:true`，不抛 JSON-RPC error**。协议就是这么分的：前者是"工具跑了但
  没成功"（路径写错、固件扫不动），客户端会把文字交给模型自己纠；后者是"协议层坏了"。
- **固件扫不动就报错，绝不回空冲突列表**。空列表在 Agent 眼里等于"固件是对的"，这句话的后果
  是一版板。`pincontract_check` 在 `scan.ok` 为假或认出 0 个宏时直接 `isError`。

```bash
python -m pincontract mcp --selftest
#   initialize -> protocolVersion 2025-06-18
#   通知 notifications/initialized 无响应（正确）
#   tools/list -> 9 个工具：pincontract_gen, pincontract_check, ...
#   协议自检：通过
```

## 七、三个测试案例

都是可直接跑的完整场景，固件样本在 `fixtures/firmware/`。

| 案例 | 快照 | 固件 | 期望 |
|---|---|---|---|
| 1. 干净板 | `case1-esp32s3-clean.json` | `esp32s3-good/app_pins.h` | 0 差异，退出码 0 |
| 2. 改版漂移 | `case2-esp32s3-repin.json`（LED 挪到 IO7） | `esp32s3-drift/app_pins.h`（还写 4） | 1 条 `PIN_NUMBER_MISMATCH`，指出应改 7，退出码 2 |
| 3. 双主控抢线 | `case3-multi-controller.json`（ESP32 + STM32） | `mcu-b/mcu_b_pins.h` | 2 条 `NET_SHARED_BY_CONTROLLERS` + 2 条 `FIRMWARE_PIN_ON_RESERVED`，退出码 2 |

案例 2 有个反向对照：同一份漂移固件对着**旧**快照（case1）跑是 0 差异。这证明报的错真来自设计变更，不是工具噪声。

跑法：

```bash
python -m pincontract check fixtures/case2-esp32s3-repin.json --firmware fixtures/firmware/esp32s3-drift
```

## 八、判据都带理由

`check` 报的每一类差异，都是踩过误报之后定下来的：

| 代码 | 级别 | 判据 |
|---|---|---|
| `PIN_NUMBER_MISMATCH` | error | 宏名对得上网络，但固件写的编号和原理图不符 |
| `PIN_IS_MODULE_PAD` | error | 把模块焊盘号当 IO 号写了（焊盘 4 ≠ GPIO 4） |
| `NET_SHARED_BY_CONTROLLERS` | error | 一条网络挂了两只以上主控脚，固件不能各自驱动 |
| `FIRMWARE_PIN_ON_RESERVED` | error/warn | 固件指向的脚是 EN/BOOT/USB 这类固定功能脚 |
| `NET_NOT_IN_SCHEMATIC` | error | 宏名里带的网络名在原理图上不存在（笔误或图改过） |
| `FIRMWARE_PIN_DUPLICATE` | error | 同一只脚被指向**不同网络**的多个宏占用 |
| `PIN_NOT_IN_SCHEMATIC` | warn | 宏的编号不存在于任何主控 |
| `SIGNAL_MISSING_IN_FIRMWARE` | info | 原理图接了信号，固件没有对应宏 |
| `FIRMWARE_CONDITIONAL_DEFINE` | warn | 宏落在 `#if`/`#ifdef` 分支里且分支求不出来，无法判定哪条生效 |
| `FIRMWARE_PIN_UNRESOLVED` | warn | 规则表里没有把这颗主控的脚名换算成固件引脚号的规则，工具不猜编号 |

几条特意留的余地：

- `GPIO_NUM_5` 和 `(gpio_num_t)5` 是同一只脚的两种写法，不算冲突——只有指向**不同网络**才算。
- 电源/地脚、固定功能脚不进 `SIGNAL_MISSING_IN_FIRMWARE`，否则每条板子刷十几条噪音。
- `warn` / `info` 不影响退出码。CI 只该被真错误拦住；要连 warn 一起拦就加 `--strict`。
- `FIRMWARE_PIN_UNRESOLVED` 刻意留在 `warn`：它说的是"这只脚我没有规则去换算"，
  不是"固件写错了"。老工程接入时一次冒出十几只脚很正常，默认就拦会把渐进接入的人挡在门外。
  代价是**规则缺口本身不会让 CI 变红**——要把它当硬门槛，用 `--strict`（warn 也算失败），
  或先跑 `python -m pincontract rules --snapshot snapshot.json` 看覆盖率、把缺的规则补进
  `fixtures/pin-rules.json`。补完之后这只脚会变成真正的 `PIN_NUMBER_MISMATCH` error。
- 板卡版本这类条件编译，`#if 0` 整块跳过，认得出来的分支按 `--define` 求值；求不出来的降级成 `FIRMWARE_CONDITIONAL_DEFINE`（warn），不会硬报 mismatch：

```bash
# 头文件里是 #if BOARD_REV == 1 ... #else ... #endif
python -m pincontract check snapshot.json --firmware src/ --define BOARD_REV=2
```

  不给 `--define` 时两条分支的定义都会进扫描并标 conditional，报告里明说"无法判定活动分支"，退出码仍是 0。
  条件编译求值分三态：`on` / `off` / `maybe`。**确定不编译**的分支（`#if 0`、`#if 1` 的
  `#else`、外层已经 off 的嵌套块）里写什么都是 no-op，包括 `#undef`——那里的 `#undef`
  不会把宏标成"可能撤下"，所以不会把一条真 error 降成 warn。只有真求不出来的分支才标 conditional。
- 零填充脚号按 C 语义解析：`010` 是八进制 8，`08` 直接报非法八进制；生成头文件时一律输出十进制，不会写出 `#define X 08` 这种编译器拒绝的东西。

## 九、接进 CI

退出码就是为了这个设计的：`0` 干净、`1` 输入错误、`2` 有 error 级差异、`3`（仅 `fix`）有可自动修项但还没写回。

```yaml
# .github/workflows/pin-contract.yml（本仓库自带，改路径即可用）
- name: 固件引脚 vs 原理图
  run: |
    python -m pincontract capture --project "$PROJECT" --out snapshot.json
    python -m pincontract check snapshot.json --firmware firmware/
```

原理图改版后忘了同步固件，PR 会红。这是这套工具最实际的用法。

**check 不会假装成功**——这是它唯一的立身之本，所以下面几种情况一律 `exit 1` 而不是绿着放过：

| 情形 | 以前 | 现在 |
|---|---|---|
| `--firmware` 路径不存在 | exit 0，CI 绿 | `FIRMWARE_PATH_MISSING`，exit 1 |
| 固件是空文件 / 二进制 / 一个宏都没有 | exit 0 | `FIRMWARE_EMPTY` / `FIRMWARE_BINARY` / 提示没扫到宏，exit 1 |
| 契约自己就有 error（比如图里没主控） | 只报固件差异，契约 error 被吞 | `CONTRACT_NO_CONTROLLER` 等进报告与退出码，exit 2 |
| 多页采集有一页读失败 | 缺页也写快照，看着像完整数据 | `pincontract capture --all-pages` 直接拒绝写出，exit 1 |

本仓库的 CI 不靠「有没有 snapshot.json」来决定跑不跑：它固定拿 `fixtures/` 里的快照跑三条断言——生成的头文件必须过自己的 check、漂移的固件必须被判红、坏输入必须失败。任何一条不成立就红。

### 别的仓库怎么接（GitHub Action）

仓库带了一个 composite action（`action.yml`），任何 GitHub 仓库一行接入，快照 + 固件目录传进去即可：

```yaml
# 你的仓库 .github/workflows/pin-guard.yml
name: pin-guard
on: [push, pull_request]
jobs:
  pins:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12" }
      - uses: wdfdsyhb/pincontract@v0.31.1
        with:
          snapshot: docs/snapshot.json   # pincontract capture 产物（或同构 fixture）
          firmware: firmware/            # 固件源码目录
          install-ref: v0.31.1            # 生产建议钉 tag（只认 vX.Y.Z 或 40 位 commit；经 env 进入 bash，$(...) 不会先执行）
```

有 error 就红，报告全文在 log 里。可选开关：`rules`（自定义规则表）、`prefix`（宏前缀）、`baseline`（历史冲突基线，老工程接入不一夜全红）。

### pre-commit

`.pre-commit-hooks.yaml` 也带上了：

```yaml
# 你的仓库 .pre-commit-config.yaml
repos:
  - repo: https://github.com/wdfdsyhb/pincontract
    rev: v0.31.1
    hooks:
      - id: pincontract-check
        args: ["docs/snapshot.json", "--firmware", "firmware/app"]
```

提交前当场对账，漂移的宏到不了远端。

### 工具能力与案例包

工具能力按「输入 / EDA 操作 / 输出 / 验收方法」四要素拆解见
[docs/CAPABILITY.md](docs/CAPABILITY.md)；三个独立案例 + 修复闭环 + 四条异常路径的
复现命令与真实运行输出见 [docs/CASES.md](docs/CASES.md)；Agent 宿主可直接安装的
Skill 包装见 [skills/pincontract/SKILL.md](skills/pincontract/SKILL.md)。

### 模型兼容性实测

四家模型厂商实测全部 PASS（v0.31.1 / commit 3a6ad34 / 2026-12-16 22:27–22:46，同一份输入报告）：
DeepSeek `deepseek-flash`、通义 `qwen-plus`、豆包 `doubao-seed-2-1-pro-260915`、智谱 `glm-4.5-air`（本轮 glm-4.5-flash 遇 429 限流，glm-4.5-air 一次通过）。
其中 `deepseek-flash` 是低成本的 flash 档模型，照样通过判定——
说明这个任务对模型能力要求不高，用便宜模型就够。每次发版都重跑（历史：0.1.0 / 0.13.0 / 0.14.0 /
0.23.0 / 0.24.0 / 0.25.0 / 0.26.0 / 0.27.0 / 0.28.0 / 0.28.1 / 0.29.0 / 0.30.0 / 0.31.0 十三轮），因为加分条款要求「同一作品版本」。

`explain` 子命令把 check 报告交给不同厂商的大模型逐条解释（DeepSeek / 通义 / 豆包 / GLM
预设，标准库直调 OpenAI 兼容接口，key 只走环境变量）。同一份输入
`demo/compat/report.json`，判定用 `docs/compat/verify_compat.py` 自动核对模型是否
复述了期望编号与网络名。实测命令与记录见 [docs/COMPAT.md](docs/COMPAT.md)。

## 十、目标验收表

对照立项时写的目标，逐条给可核验的证据。

| # | 立项目标 | 怎么验 | 结果 |
|---|---|---|---|
| 1 | 从真实 EDA 工程生成固件引脚头文件 | `python -m pincontract capture --project pincontract-demo --header demo/board_pins.h` | ✅ 实跑，22 器件 8 网络，产出 104 行头文件 |
| 2 | 生成物带完整溯源（哪张图、哪份规则、哪次快照） | `python -m pincontract gen fixtures/case1-esp32s3-clean.json -o out/case1.h`，看 banner：工程/图页/快照 SHA/规则 SHA/重生成命令 | ✅ 实跑，banner 在文件前 12 行 |
| 3 | 每只脚都能追到网表，不是猜 | 同上加 `--markdown out/case1.md`，逐脚列 net/role/固件编号 | ✅ 实跑，31 只脚全列 |
| 4 | 推导不出编号时不猜、留空 | `unresolved` 字段 + 测试 `test_unknown_pin_has_no_guess` | ✅ |
| 5 | 抓出"改版后固件没跟上" | 案例 2：报 `PIN_NUMBER_MISMATCH` 并给正确编号 | ✅ 退出码 2 |
| 6 | 同一份固件对旧图不误报 | 案例 2 对照：drift 固件 × case1 快照 = 0 差异 | ✅ |
| 7 | 抓出多主控抢线 | 案例 3：2 条 `NET_SHARED_BY_CONTROLLERS` | ✅ |
| 8 | 能就地修复且不改风格 | `pincontract fix --apply` 保留 `GPIO_NUM_n` / `"PA5"` 原写法 | ✅ `pincontract/fix.py` |
| 9 | 网表静音时拒绝出结论 | `case3-netlist-muted.json` 抛 `NETLIST_MUTED` | ✅ `test_muted_netlist_is_an_error` |
| 10 | 至少 3 个可运行测试案例 | 见第七节，全部实跑 | ✅ |
| 11 | 自动化测试 | `python -m unittest discover -s tests` | ✅ 1012 tests OK（行为用例 CI ubuntu 真跑）（含 explain/PCB 对账/diff/STM32 HAL/多页合并/脚名归一化/生成物自洽/坏输入与写回安全/真实 3 页与 5 页工程用例） |
| 12 | 零依赖、评委机器直接跑 | 只用标准库 | ✅ |
| 13 | 能进 CI | 退出码 0/1/2 语义 + 自带 workflow | ✅ |
| 14 | 老工程能渐进接入，不被历史问题一夜卡死 | `check --write-baseline` 签收一次，之后 `--baseline` 只报新增，压掉的条数照打 | ✅ 压 2 条报 0 条，退出码 0 |
| 15 | 改版时能说清「要改哪几行」 | `impact old.json new.json --firmware src/`，新冲突与改版前的老账分开列 | ✅ 变更 2 条 / 新增冲突 1 条 / 老账 1 条 |
| 16 | 结果能直接给人看，不依赖网络 | `gen ... --html board.html`，单文件无外链 | ✅ 11 KB 单页，离线可开 |
| 17 | 改固件时能边改边看，不必反复敲命令 | `check snapshot.json --firmware src/ --watch`，保存即重跑，每轮报变了几个文件与最新退出码 | ✅ 追加一只宏后第 2 轮自动发现，条数 2 → 3 |
| 18 | 不敢让工具直接改文件时也有办法 | `fix ... --patch fix.patch` 出标准 unified diff，`git apply` 生效；`--backup-dir` 先备份，写完重读对账 | ✅ 补丁含 `-4`/`+7` 两行，源码在打补丁前未被改动 |
| 19 | 规则表本身能被检查，缺口能补 | `rules` 查正则/重复 id/字段/覆盖率；`rules --snapshot X --init -o draft.json` 出草案 | ✅ case1 / case5 用内置表均 100% 覆盖、提示无需补规则；换一张只剩 IO 规则的薄表 + case5 才生成 `auto-pa`/`auto-pb` 两条（实测） |
| 20 | 同一份契约能导到别的生态 | `gen ... --zephyr board.overlay --arduino pins_arduino.h` | ✅ ESP32 出 `<&gpio0 4 ...>`，STM32 出 `<&gpioa 5 ...>`，解析不出只写注释 |
| 21 | 别的仓库能把「引脚对不上」接进 CI | `uses: wdfdsyhb/pincontract@v0.31.1` + `snapshot`/`firmware` 两个入参 | ✅ composite action（`action.yml`），本仓库 CI 用同一退出码约定 |
| 22 | 结果页要能看、能搜、能打印 | `gen ... --html board.html`：深色跟随系统、`@media print`、页内筛选框、窄屏横滚 | ✅ `prefers-color-scheme:dark` + `pc-filter` + `.tbl-box`（回归测试锁死） |
| 23 | action 壳有自动化测试，不是只在 README 里好看 | `tests/test_action_hook.py`：静态结构（bash 数组 / install-ref 白名单 / 可选参引号）+ 等价片段真跑（空格路径、注入 BLOCK、tag/commit PASS） | ✅ WSL 环境自动跳过，CI 的 ubuntu / Git Bash 真跑 |
| 24 | 一张验收表能一键跑完、逐条断言、出报告，评委和 CI 用同一份 | `python -m pincontract selfcheck -o out/selfcheck.md`（加 `--with-tests` 连单元测试一起跑） | ✅ 23 条案例全用子进程真跑、不读预设结果，生成 Markdown 报告；报告另附 34 条目标的覆盖分档（22 条当场验证 / 10 条另有证据 / 2 条人工）；退出码 0 全过 / 2 有断言失败，已接进 CI 门禁 |
| 25 | 每次采集自动留痕，能看快照演进历史 | `pincontract capture ... --out snap.json` 后 `python -m pincontract history --dir .pincontract` | ✅ sha256 去重，JSONL 追加，按时间顺序显示工程/图页/器件/网络数
| 26 | 报告里能一眼看到引脚预算 KPI | `gen ... --html board.html`，看板顶部统计卡 | ✅ IO 使用率 / 保留脚占比 / 未解析数，分母为 0 显示 n/a，不崩
| 27 | 每个错误码有可查的百科页 | `python -m pincontract errors` / `errors --code X`，详见 docs/ERRORS.md | ✅ 69 个码，分快照摄取/固件扫描/契约生成/固件校验/图板对账/改版对比/电气规则七阶段，含处理建议
| 28 | 交互式引导演示，不用记命令 | `python demo.py --interactive`，选案例→看冲突→fix→复验 | ✅ 3 案例，fix 只改临时副本不碰 fixtures，EOF/Ctrl-C 优雅退出
| 29 | 大网表性能可复测 | `python tools/benchmark.py --sizes 100,500,2000`，docs/BENCHMARK.md | ✅ 真跑 gen/check 子进程取中位数，2000 信号 check 约 1.3s
| 30 | 编辑器里直接 pinpoint 问题行 | `.vscode/tasks.json` + problemMatcher，docs/VSCODE.md | ✅ check/selfcheck 两个 Task，错误带文件:行号进 Problems 面板
| 31 | 报名立项目标逐条可核验，不是自说自话 | `python -m pincontract evidence -o docs/AI-EVIDENCE.md` | ✅ 逐字引用 goal-v2.txt 原文 14 条，每条给实现位置 + 复跑命令 + 真跑证据，复用 selfcheck 引擎真跑，14/14 兑现；`selfcheck --with-evidence` 一次出两份报告
| 32 | 在线演示页的数据不手写，永远与真产物一致 | `python tools/render_site.py` 从 `out/selfcheck.md` 与 `docs/AI-EVIDENCE.md` 解析注入 `index.html`；`render_site.py --check` 校验 | ✅ 两处表格共 28 行全部由产物生成，CI 加 `--check` 门禁，时间戳归一化避免误报
| 33 | Zephyr 工程引脚写在设备树里也能校验 | `check snapshot.json --firmware zephyr/`，目录里放 `.overlay`/`.dts`/`.dtsi` | ✅ 认 `gpios = <&gpio0 13 ...>`，`gpio0`→裸编号、`gpioa`→`PA5`；中断/时钟/DMA 不算引脚；只做脚位校验，不猜宏名与网络对应 |
| 34 | 真机现场从零画一块板，整条链路能跑通 | `easyeda sch place/connect/save` 在 EDA 4.1.123 里放 U1/R1/D1 连 5 条网络 → `python -m pincontract capture` → `gen` → `check --firmware` | ✅ 快照入库为 `fixtures/live-esp32s3-led.json`（9 条 components / 5 网络），生成 0 错 0 警，故意写错脚号能抓到 `PIN_NUMBER_MISMATCH`；`tests/test_round15_live.py` 10 条回归锁死 |

## 十一、当前状态与边界

**已端到端跑通**：`pincontract capture` → `easyeda sch read` → `pincontract gen` 这条链路在真实工程上实跑过。

![被采集的原理图](docs/images/schematic.png)

被采集的工程真身——嘉立创EDA 专业版 V4.1.123 打开 `pincontract-demo` 的 P1 页，五个功能分区（MCU / POWER / BOOT / UART / LED），粉色框是 `sch zone-draw` 画的。

证据留在 `demo/`：

| 文件 | 内容 |
|---|---|
| `demo/snapshot.json` | 从 `easyeda sch read` 原样抓下的原理图快照：22 个器件、8 条网络 |
| `demo/board_pins.h` | 由该快照生成的 104 行固件头文件 |
| `demo/contract.json` | 结构化契约（每只脚的 net / role / 固件编号 / 来源） |
| `demo/引脚表.md` | 人读版引脚表 |
| `demo/platformio.ini` | 生成的 PlatformIO 片段 |

**公开工程语料**：`demo/corpus/` 里放了从 GitHub 公开仓库抓的两份真实工程快照（CyberTrack-A1 六页 119 器件 79 网络、maze-car 一页 12 器件 27 网络且 PCB 未导入网表时如实记录），同样由 `capture --all-pages --with-pcb` 原样抓取，回归测试在 `tests/test_real_corpus.py`。Robot 板曾入库，因源仓库无显式许可证已移除，见 docs/CASES.md 的 C25 节。

被采集的工程是一块为本次演示现画的 ESP32-S3 板：ESP32-S3-WROOM-1 主控、3V3 去耦（10uF + 100nF）、EN 上拉、BOOT 上拉、GPIO4 经 1k 限流点 LED、UART0 引到 4 针排针。原理图 `sch check` 全绿（0 悬空脚 / 0 悬空线 / 0 交叉 / 0 标记重叠），快照里的网表不是靠人补出来的。

`tests/test_pincontract.py::TestRealEdaSnapshot` 里 5 条用例直接读这份真实快照，快照不存在时整组 skip —— CI 无 EDA 环境照样绿，有快照就自动升级成真数据校验。

**已验证**：真实 EDA 采集、解析、契约生成、头文件/表格/PlatformIO 输出、反向校验、自动修复、1012 个单元测试（含 5 条单页 + 5 条真实 3 页 + 6 条真实 5 页工程用例，一组专门盯「工具假装成功」的坏输入用例，以及一组盯六组共十四类固件方言（AVR 寄存器名 / SPL·CubeMX·LL 两行式 / C 常量声明 / 8051 位声明 / nRF 映射函数 / Mbed / 瑞萨 FSP / TI 两半式 / EFM32 逗号式 / XMC 逗号式 / Silabs 宏调用 / NXP `_GPIO` 后缀 / PIC XC8 四位脚号 / 端口别名两半式）的用例）、一键演示、CI workflow（5 个 job：Linux 四个 Python 版本 + Windows 3.12，覆盖率门禁 85%，compat/plan/erc 各自 ≥ 90%，干净 venv `pip install .` 验证）。全部实跑，跑法与输出见上。`out/` 是自行生成的目录，不入库。

**真机现场再造**（2026-12-12）：不是只读现成工程，而是在嘉立创EDA 专业版 4.1.123 里用
`easyeda sch place` / `sch connect` / `sch save` 从空页画出 ESP32-S3-WROOM-1 + 10k 限流 + 红色 LED，
LED_CTRL 挂 IO4，保存后由 `pincontract capture` 原样抓成 `fixtures/live-esp32s3-led.json`。
整条链路 0 错 0 警；故意把固件写成 `#define BOARD_U1_LED_CTRL 5`，`check` 当场报
`PIN_NUMBER_MISMATCH`（图上 U1.4 = IO4）。这份快照还钉住了三个只有真机才暴露的事实：
`sch read` 的 `components[]` 里混着图框（sheet）与电源标记（netflag），它们天生没有位号；
`footprint` 是对象而不是字符串；41 脚模块的 `EPAD=41`。前两条都曾让工具出错——见
`tests/test_round15_live.py`。

**真机三层校验**：在 3 页原理图 + 已布线 PCB 的 `esp32s3-ai-module-board` 上跑通「图 → 固件 → 板」三层对账，原理图侧与 PCB 侧都是 46 器件 / 32 网络，`PCB_NET_*` 冲突 0 条。命令与完整输出见 [docs/CASES.md](docs/CASES.md) 的 C7。

**明确的边界**：

- 只处理"引脚定义"这一层。不生成外设初始化代码，不判断电气参数是否合适。
- 规则表覆盖 ESP32 / STM32 / nRF / RP2040 / MSP430 / PIC / AVR / 8051 / 瑞萨 RA 九类引脚命名（PIC 分 `GPn`、`Rxn` 与 `RAn` 三套），外加 C 常量声明、HAL/SPL/CubeMX/MCUXpresso/LL 两行式、TI 裸数字两半式、EFM32 与 XMC 逗号式、Silabs 宏调用、设备树、nRF 映射函数、8051 `sbit` 位声明、Mbed `PA_5`、瑞萨 `BSP_IO_PORT`、PIC 位寻址 `LATBbits.LATB3` 等写法形态。
- 数字端口实例（i.MX RT 的 `GPIO1` + `4U`）与端口别名（ModusToolbox 的 `CYBSP_LED_PORT` + `5`）**整对不收**，只留一条说明：规则表里没有那个家族的脚名、别名定义在别的文件里，硬认会捏出「引脚 1 被两个网络占用」「应写 PA5，固件写的是 5」这种凭空的冲突。其他系列同理，要加规则才认，不加就进 `unresolved` 并写清为什么没认出来。
- 网络名拼错不自动改。改哪个名字是人的决定，工具猜一个反而把错藏起来。

## 十二、演示视频

在线看：**https://wdfdsyhb.github.io/pincontract/** —— 打开就能播，不用下载。

成片：[demo/video/pincontract-demo.mp4](demo/video/pincontract-demo.mp4)，1920×1080 / 24fps / 4 分 31 秒 / 带中文旁白。备用地址：[Release 附件](https://github.com/wdfdsyhb/pincontract/releases/download/v0.31.1/pincontract-demo.mp4)；仓库里也能直接看 [raw 直链](https://raw.githubusercontent.com/wdfdsyhb/pincontract/main/demo/video/pincontract-demo.mp4)。

画面不是录屏，是脚本真跑一遍命令、把真实 stdout 与退出码回放成终端。每条命令都当场执行，换台机器重跑，画面跟着真实结果变——不会出现"演示里能跑、你那儿不行"。

重新生成：

```bash
python tools/make_demo_video.py demo/video/pincontract-demo.mp4
```

改旁白词改 `tools/narration.py`，删掉 `demo/video/voice/` 下的缓存会重新合成语音。依赖：`pillow`、`numpy`、`edge-tts`、`ffmpeg`——只用于出片，工具本体仍是零依赖标准库。

二十幕的旁白稿与分镜说明见 `docs/SUBMIT.md`。

## 十三、为什么值得做

官方选题里有"嵌入式开发 AI 助手"，多数做法是让 AI 直接写固件。这条路的问题在于：AI 写代码需要引脚信息，而引脚信息恰恰是最容易错、最难验证的那部分。让 AI 猜引脚，等于把最不可靠的环节交给最会编的东西。

这套工具反过来——先把引脚事实固定成机器可校验的契约，再让任何一方（人、AI、CI）去对。契约本身来自官方网表，不带猜测。

在这个基础上接 AI 才有意义：AI 不用猜 IO4 是 LED 还是按键，它读契约就知道。

## 十三点五、契约兼容性、引脚规划与电气规则检查

三个新子命令，都只读快照/契约，不联网、不触 EDA：

**契约兼容性（compat）**：比较两份 `contract.json` 的公开宏面，按 SemVer 给结论。

```text
python -m pincontract compat old.json new.json --fail-on breaking --current-version 1.4.2
```

- `BREAKING`（大版本）：宏被删、改名、换脚、值类型变了（数字 ↔ 字符串）
- `ADDITIVE`（次版本）：只新增宏，旧固件照常
- `PATCH`：宏面完全一致

**引脚规划（plan）**：在契约的空闲脚里按需求挑脚，每个分配写清理由，排除清单写清原因。

```text
python -m pincontract plan snapshot.json --need "LED:2,I2C"
```

只从 `spare` 脚里挑；保留脚 / 已接信号 / 电源地分别进排除清单；I2C/SPI/UART 按组算脚（I2C 一路 2 脚）。

**电气规则检查（erc，ERC-lite）**：从网表直接判四类问题——LED 缺限流电阻、I2C 缺上拉、按键无上下拉、器件电源脚电压与电源轨不符（最后一项是 error，其余 warn）。

```text
python -m pincontract erc snapshot.json
```

四条规则不依赖规则表家族规则，换芯片也能查。详见 [docs/ERC.md](docs/ERC.md)。
规则表的家族过滤、元数据字段与极性三级见 [docs/RULES.md](docs/RULES.md)。

---

## 十四、快照历史、错误码百科与配套工具

采集、生成、校验这条主线之外，补了七件让日常用起来更顺手的东西。

**快照历史**：`pincontract capture` 写出快照后自动归档一条记录到 `.pincontract/history.jsonl`（按 sha256 去重，同一份抓两次只记一次）。`python -m pincontract history` 按时间列出每次采集的工程、图页、器件数、网络数、网表是否可用。它和 `diff` 互补：history 记"抓过哪些"，diff 算"两份差在哪"。

**引脚预算 KPI**：看板顶部多了三张卡——IO 使用率、保留脚占比、未解析数。分母为 0 显示 n/a，不崩。

**错误码百科**：`python -m pincontract errors` 列出全部 69 个诊断码，按七个阶段分组，每个码带含义和处理建议；`errors --code PIN_NUMBER_MISMATCH` 查单个。完整版同步在 `docs/ERRORS.md`，报告里的码可以对着搜。

**交互式演示**：`python demo.py --interactive` 引导选案例（干净 / 漂移可修 / 多主控）、看真实 check 输出、问要不要 fix、再复验。fix 只作用于临时复制的固件，不碰 fixtures 源文件。

**在线演示页**：`index.html`（GitHub Pages）内嵌 selfcheck 的 14 项验收表与 evidence 的 14 条立项自证，`docs/demo-dashboard.html` 是真实跑 `gen --html` 生成的看板，打开即看、不用下载。两处表格都由 `python tools/render_site.py` 从 `out/selfcheck.md` 与 `docs/AI-EVIDENCE.md` 解析注入，页面不手写任何一条数据；CI 用 `render_site.py --check` 卡住页面与真产物不一致的情况（时间戳已归一化，不会误报）。

**性能基准**：`tools/benchmark.py` 生成大网表真跑 gen/check，取多次中位数；用法和实测见 `docs/BENCHMARK.md`。

**VS Code 集成**：`.vscode/tasks.json` 提供 check / selfcheck 两个 Task，配 problemMatcher 把错误连文件带行号送进 Problems 面板。用法见 `docs/VSCODE.md`。

**页面数据不手写**：`python tools/render_site.py` 解析 `out/selfcheck.md` 与 `docs/AI-EVIDENCE.md`，把两张表注入 `index.html` 的标记区（`<!-- SELFCHECK:START -->` / `<!-- EVIDENCE:START -->`）。`render_site.py --check` 校验页面是否落后于真产物，CI 里挂着这条门禁；比对前把时间戳归一化，产物重跑不会误报。

**立项自证**：`python -m pincontract evidence` 把报名时提交的 `docs/goal-v2.txt` 逐字拆成 14 条，每条对照实现位置、可复跑命令与真跑证据，生成 `docs/AI-EVIDENCE.md`。它和 selfcheck 的分工是：selfcheck 对照 README 验收表（交付了什么），evidence 对照报名目标（当初承诺了什么、兑没兑现）。两者共用同一套子进程真跑引擎，不读预设结果。`selfcheck --with-evidence` 一次把两份都出。
## 许可

MIT，见 `LICENSE`。