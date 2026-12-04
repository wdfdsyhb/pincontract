# 报名立项与演示录制

两件事：填赛事页的表单、录一段视频。文案都在下面，照着粘。

## 一、报名立项表

赛事页 https://oshwhub.com/activities/ai-hardware-tool-ecosystem 点【报名立项】。

**赛道**：工具生态赛道

**项目名称**

```
pincontract —— 固件-硬件引脚契约生成器
```

**一句话介绍**（表单里如果有短描述字段，粘这句）

```
从嘉立创EDA原理图的权威网表反向生成固件引脚头文件，并在固件改动后反查原理图冲突，把"引脚定义三份表"收成一份可校验的契约。
```

**立项目标**（长文本框，直接粘）

```
一、要解决的问题
一块板子的引脚定义通常散在三处：原理图上连着网络、BOM 或选型表里记着脚名、固件代码里写死编号。三处靠人和 Excel 同步，改一处漏两处，接错线打一版板就是几百块和两周工期。
现有工具都在"从需求画板"这个方向上，没有工具管"画完板之后，固件那边的编号还对不对"。

二、做什么
一个纯 Python 标准库实现的命令行工具，两个方向：
正向 gen：读嘉立创EDA CLI 的 sch read 输出（每只脚带 JSON 权威网表，不是几何猜的），推导每只脚的固件编号，生成 board_pins.h、PlatformIO 片段、逐脚表格。
反向 check：扫现有固件源码里的 #define，逐条比对原理图，报出编号漂移、网络改了宏名没改、多主控抢同一根网络、把模块焊盘号当 IO 号用等冲突，并给出修复建议。
修复 fix：对答案唯一的冲突（编号漂移、焊盘号误用）自动改写，保留固件原有的写法风格；答案有两个方向的冲突（宏名 vs 原理图）只报不改。

三、怎么接入嘉立创EDA
通过官方 easyeda CLI 的 sch read 子命令取快照。工具本身不碰 GUI、不猜几何、不用截图识别——引脚到网络的映射来自官方制造网表，与 sch check 同源。
工具离线也能跑：仓库内提供三份可复现的测试快照，评委不需要装 EDA 就能验完整链路（python demo.py 或 python -m unittest）。

四、为什么值得做
AI 生成引脚定义这件事本身不可靠——模型不知道你的板子怎么接的。可靠的做法是先有一份从工程数据导出的契约，让 AI 和人都对着契约写代码，写错了立刻被 check 拦住。这是 AI 辅助硬件开发里最底层的一块基础设施。

五、交付物
GitHub 公开仓库（中文 README + 13 条目标验收表 + 3 个可运行测试案例 + 31 个单元测试 + 四幕演示脚本 + CI 配置）、演示视频。
```

## 二、演示视频脚本

目标：让人在三分钟内看懂问题存在、工具管用、异常时怎么处理。不露脸也行，屏幕录制加旁白就够。

设备：屏幕录制（OBS 或 Win+G），分辨率 1080p，鼠标移动慢一点。

### 第 0 幕 开场（20 秒）

画面：编辑器里并排两个文件——原理图截图（或 EDA 窗口）和 `app_pins.h`。

旁白：

> 一块板子的引脚，在原理图上连着网络，在固件里写死编号。中间靠人同步。改一处漏一处，就是打一版废板。

### 第 1 幕 从原理图生成契约（40 秒）

操作：先 `python capture.py --health` 亮出链路已连，再跑 `python capture.py --project pincontract-demo --header demo/board_pins.h`，让「器件名回填 8 个 / 22 器件 8 网络 / 主控 1｜可分配脚 1｜信号 5」那几行停住两秒。

备用（评委机器没有 EDA）：`python -m pincontract gen fixtures/case1-esp32s3-clean.json -o board_pins.h`，旁白里说明这是同一份快照格式。

然后打开生成的 `board_pins.h`，滚到 banner 那一段停下。

旁白：

> 头文件顶部写了它是从哪份快照、哪份规则、什么时间生成的，还给两条重生成命令。评审和同事看到这个文件，能一路追回原理图。

继续往下滚，指到 `BOARD_U1_LED_CTRL 4`、`SPARE_IO6`、`LOCKED_USB_D 19` 三段。

> 接了信号的脚给宏，没接的空脚单列一段——改板时最该派活的就是这些。锁定段是 EN、BOOT、USB 这类不能动的脚。

### 第 2 幕 现有固件不误报（25 秒）

操作：`python -m pincontract check fixtures/case1-esp32s3-clean.json --firmware fixtures/firmware/esp32s3-good`

旁白：

> 先证明它不乱叫。这份固件里的写法有 `GPIO_NUM_5` 也有 `(gpio_num_t)5`，同一只脚的两种别名，工具认得出来，不当冲突报。

### 第 3 幕 改版漂移被拦住（50 秒）★ 核心

操作：`python -m pincontract check fixtures/case2-esp32s3-repin.json --firmware fixtures/firmware/esp32s3-drift`

停住，让报错完整显示。旁白念出关键那行：

> `PIN_NUMBER_MISMATCH app_pins.h:7 BOARD_U1_LED_CTRL 指向网络 LED_CTRL，原理图上该网络挂在 U1.7（脚名 IO7，应写 7），固件写的是 4`

> 原理图上把 LED 从 IO4 挪到 IO7 了，固件还写着 4。编译能过，烧进去灯不亮，查半天。

再看机器可读的那份：`--json` 输出，指到 `"code": "PIN_NUMBER_MISMATCH"` 和 `"fix"` 字段。

> 每条冲突都带机器能读的代码和修复建议，可以直接接进 CI 卡门禁。退出码 2 表示有 error。

### 第 4 幕 修复并回归（40 秒）

操作：`python -m pincontract fix fixtures/case2-esp32s3-repin.json --firmware <目录>` 先看 diff，再 `--apply`，再跑一次 check。

旁白：

> 编号漂移的答案是唯一的，工具直接改，还保留你原来的写法——`GPIO_NUM_4` 就改成 `GPIO_NUM_7`，不给你统一成裸数字。改完再 check，零差异。

### 第 5 幕 异常处理（35 秒）★ 评审要看这个

演示两件工具不硬猜的事。

**一、网表静音**：`python -m pincontract check fixtures/case3-netlist-muted.json --firmware ...`

> 这份快照里 `netlistAvailable` 是 false，也就是 EDA 这次没给出网表。这时候所有脚都显示未连接——但那是工具没拿到数据，不是设计结论。所以直接报错退出，不生成一份"全是断线"的假报告。

**二、多主控抢线**：`python -m pincontract check fixtures/case3-multi-controller.json --firmware fixtures/firmware/mcu-b`

> 这块板子上 ESP32 和 STM32 都接到了 LED_CTRL。工具报的是 `NET_SHARED_BY_CONTROLLERS`，并且把两个 owner 都列出来。这种冲突比脚号写错严重得多，所以它先报这个，不再纠结脚号。

**三、宏名笔误**：改一个宏名成 `LED_CONTROL`，重跑。

> `NET_NOT_IN_SCHEMATIC` —— 全图没有这个网络。这种情况工具只报不改，因为答案有两个方向：可能宏名写错了，也可能原理图漏了这根线。猜一个就把分歧抹掉了。

### 第 6 幕 收尾（20 秒）

画面：`python -m unittest discover -s tests -v` 跑到 OK，31 个用例。

旁白：

> 工具本身零依赖，纯标准库，评委机器上装个 Python 就能跑。三份测试快照都在仓库里，不需要 EDA 环境就能验完整链路。

## 三、录制检查表

- [ ] 终端字号调到 18pt 以上，观众看得清
- [ ] 先在干净目录跑一遍，确认没有残留的 `board_pins.h` 影响演示
- [ ] 第 3 幕的报错信息要停够 3 秒，别一闪而过
- [ ] 第 5 幕三个异常都要露出来，这是评审维度里"条件变化/异常时的处理"
- [ ] 视频简介里带 `#嘉立创EDA AI生态热身赛`
- [ ] 视频简介里写清楚复现命令，方便评审自己跑

## 四、视频简介模板

```
#嘉立创EDA AI生态热身赛 #工具生态赛道

pincontract —— 从嘉立创EDA原理图反向生成固件引脚契约。

解决的问题：引脚定义散在原理图、选型表、固件代码三处，靠人同步，改一处漏两处。

复现（不需要 EDA 环境，仓库内自带三份快照）：
  git clone <仓库地址> && cd pincontract
  python demo.py                      # 四幕演示
  python -m unittest discover -s tests  # 31 个单元测试

接真实 EDA 工程：
  python capture.py --health
  python capture.py --project <工程名> --header board_pins.h
```
