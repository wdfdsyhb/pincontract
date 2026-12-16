# 报名立项与作品提交

两件事：填赛事页的表单、把仓库和视频交上去。文案都在下面，照着粘。

- 仓库：https://github.com/wdfdsyhb/pincontract
- 成片：`demo/video/pincontract-demo.mp4`（也在仓库里）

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
GitHub 公开仓库 https://github.com/wdfdsyhb/pincontract（中文 README + 34 条目标验收表 + 3 个可运行测试案例 + 1012 个单元测试 + 20 幕演示视频 + 离线六幕 demo.py + selfcheck 一键验收自检 + CI 配置）。
```

## 二、演示视频（已生成）

成片在 `demo/video/pincontract-demo.mp4`，4 分 31 秒，1920×1080，中文旁白。

做法跟原计划的录屏不同：`tools/make_demo_video.py` 真跑每一幕的命令，把真实 stdout 与退出码回放成终端动画，按旁白语音时长铺画面。好处是不用手速节奏、换机器重跑画面跟着真实结果变。

重新出片：

```bash
python tools/make_demo_video.py demo/video/pincontract-demo.mp4
```

改词改 `tools/narration.py`，删 `demo/video/voice/` 重新合成语音。

### 二十幕分镜

| # | 幕 | 画面内容 | 在证明什么 |
|---|---|---|---|
| 1 | title | 一句话立题 | 同一只脚有三份定义 |
| 2 | problem | 三行对照：原理图 / 选型表 / 固件 | 三处靠人同步 |
| 3 | accident | 改版把 LED 从 IO4 挪到 IO7，固件那个 4 没人改 | 编译能过，只是不对 |
| 4 | link | `pincontract capture --health` 亮链路 | 网表来自官方接口，不是几何猜 |
| 5 | capture | `pincontract capture --project pincontract-demo --header board_pins.h` | 22 器件 8 网络一条命令 |
| 6 | header | 打开 `demo/board_pins.h` banner 与三段分段 | 产物自带溯源，按角色分段 |
| 7 | real | 五页原理图 + 已布线板，36 器件 36 网络 | 换一份真机导出的工程照样跑 |
| 8 | live | 今天从空页全 CLI 画的 ESP32-S3 板：`gen` 零警告，`check` 报 5 应为 4，退出码 2 | 不是仿真数据，现场可复现 |
| 9 | pcb | 图与板对账，4 条差异带修复动作 | 打样前该拦的都在这里 |
| 10 | realnames | `PA5_SPI1_SCK` 这类带功能后缀的脚名 | 切段匹配，报告仍用原始脚名 |
| 11 | clean | 同一只脚的两种写法不误报 | 不乱叫 |
| 12 | drift | 改版后 `check` 报 PIN_NUMBER_MISMATCH，退出码 2 | 抓得住漂移，CI 能拦 |
| 13 | fix | `fix --apply` 就地改，保留原写法，再查零差异 | 答案唯一才动手 |
| 14 | compat | 旧契约对新契约逐宏比对，报 BREAKING，退出码 2 | 改版是否影响下游，一句话说清 |
| 15 | plan | 按 LED×2 / KEY×1 / I2C×1 从空闲脚挑脚，写明理由与排除项 | 板子还没接线，先排一排 |
| 16 | erc | I2C 上拉、按键悬空、LED 限流、电压对不上一层报出 | 接上线还有一道电气粗查 |
| 17 | muted | 网表静音 → 报错退出，不出假报告 | 拿不到数据不等于没连接 |
| 18 | shared | 两主控抢同一根线 → 先报短接 | 严重度排序 |
| 19 | noscan | 空宏目录跑 case4：固件侧没核对就写明，图板对账照查，退出码 1 | 没比对过就不说「干净」 |
| 20 | end | 测试全绿、零依赖、13 份构造快照 + 4 份真机导出快照 + 2 份公开工程语料 | 评委机器能验完整链路 |

## 三、发布前检查表

- [ ] 成片 `demo/video/pincontract-demo.mp4` 已随仓库提交（8.2 MB，GitHub 直接放得下）
- [ ] 字幕/旁白里提到的器件数与网络数与 `demo/snapshot.json` 一致（22 / 8）
- [ ] README 第十节的验收表编号与成片一致（测试数以 README 当前为准）
- [ ] 视频简介里带 `#嘉立创EDA AI生态热身赛`
- [ ] 视频简介里写清楚复现命令，方便评审自己跑

## 四、视频简介模板

```
#嘉立创EDA AI生态热身赛 #工具生态赛道

pincontract —— 从嘉立创EDA原理图反向生成固件引脚契约。

解决的问题：引脚定义散在原理图、选型表、固件代码三处，靠人同步，改一处漏两处。

复现（不需要 EDA 环境，仓库内自带 13 份构造快照 + 4 份真机导出快照 + 2 份公开工程语料）：
  git clone https://github.com/wdfdsyhb/pincontract && cd pincontract
  python demo.py                      # 六幕演示
  python -m unittest discover -s tests  # 1012 个单元测试
   python -m pincontract selfcheck -o out/selfcheck.md  # 一键验收自检（23 条真跑断言 + 34 条目标覆盖分档）

接真实 EDA 工程：
  python -m pincontract capture --health
  python -m pincontract capture --project <工程名> --header board_pins.h
```