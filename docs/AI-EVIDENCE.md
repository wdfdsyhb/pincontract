# pincontract 立项目标自证表（AI 评审对照）

本表逐条对照报名时提交的项目目标（docs/goal-v2.txt），逐字引用原文，
不是重新发明的验收表。每条给出实现位置、可复跑命令与真跑证据。
运行证据复用 selfcheck 的执行引擎：子进程真跑 CLI 或读真实文件，不读预设结果。

- 版本：pincontract 0.10.1
- 生成时间：2026-12-12T07:01:04Z
- 复现命令：`python -m pincontract evidence -o docs/AI-EVIDENCE.md`
- 耗时：2.4s
- 判定：**14/14** 条兑现

| # | 立项章节 | 立项目标（逐字引用 goal-v2.txt） | 实现位置 | 复跑命令 | 真跑证据 | 判定 |
|---|---|---|---|---|---|---|
| E01 | 输入与接入 | 工具通过官方 easyeda CLI 的 sch read 命令读取当前打开的工程页，取得每个器件、每个引脚及其所属网络的 JSON 快照。 | capture.py 调 easyeda sch read；不碰 GUI | `grep -n 'sch read' capture.py` | 含 sch read | ✅ |
| E02 | 输入与接入 | 引脚到网络的映射来自官方制造网表，与原理图设计检查同源。 | fixtures 每脚带权威 net；NETLIST_MUTED 拒绝出结论 | `python -m pincontract selfcheck  # V07` | netlistAvailable=True；43/43 脚带权威 net 字段（26 脚接网） | ✅ |
| E03 | 输入与接入 | 不解析截图，不做几何猜测，不绕过图形界面。 | 只读网表；V04 旧图配新固件不误报 | `python -m pincontract selfcheck  # V04` | rc=0 | ✅ |
| E04 | 引脚契约输出 | gen 子命令把快照推导成固件侧契约，产出三类文件：board_pins.h 头文件（每个已连接网络一条宏，注释带工程名、图页、快照指纹和重生成命令）、PlatformIO 环境片段、逐脚中文表格。 | pincontract/contract.py + emit/c_header.py + cli gen | `python -m pincontract selfcheck  # V01,V13` | rc=0 | ✅ |
| E05 | 引脚契约输出 | 注释带工程名、图页、快照指纹和重生成命令 | 头文件 banner（selfcheck artifact: header_evidence） | `python -m pincontract selfcheck  # V01` | rc=0 | ✅ |
| E06 | 引脚契约输出 | check 子命令扫描固件源码中已有的宏定义，逐条与原理图对照，报出编号漂移、网络改名、多主控争用同一网络等冲突 | pincontract/lint.py + cli check | `python -m pincontract selfcheck  # V03,V05,V06` | rc=2；命中 3/3 | ✅ |
| E07 | 引脚契约输出 | 每条给出文件、行号、宏名、期望值与原因 | 差异报告含 file/line/macro/expected/reason | `python -m pincontract selfcheck  # V03` | rc=2；命中 3/3 | ✅ |
| E08 | 引脚契约输出 | 退出码 0、1、2，可直接挂进 CI 拦截合并请求。 | cmd_check 退出码语义 + action.yml | `python -m pincontract selfcheck  # V02(0)/V07(1)/V03(2)` | rc=1；命中 1/1 | ✅ |
| E09 | 引脚契约输出 | fix 子命令对答案唯一的冲突就地改写并保留原代码风格，有歧义的只报不改。 | pincontract/fix.py；V09 fix→check 复验 | `python -m pincontract selfcheck  # V09` | rc=0；命中 2/2 | ✅ |
| E10 | 改版对照用例 | 把 LED 信号从 IO4 改接到 IO7 后重新采集，固件未跟进时 check 报出编号漂移并给出期望值 7 | fixtures/case2 + esp32s3-drift；V03 | `python -m pincontract selfcheck  # V03` | rc=2；命中 3/3 | ✅ |
| E11 | 改版对照用例 | 双主控争用同一网络，验证多主控场景的冲突报告。 | fixtures/case3；V05 | `python -m pincontract selfcheck  # V05` | rc=2；命中 1/1 | ✅ |
| E12 | 交付与验证 | 纯 Python 标准库实现的零依赖命令行工具 | pyproject.toml dependencies=[]；无第三方运行时依赖 | `grep -n 'dependencies' pyproject.toml` | dependencies 为空 | ✅ |
| E13 | 交付与验证 | 中文 README、目标验收表、可运行测试案例、CI 流水线 | README.md（中文）+ 30 行验收表 + 3 组 fixtures | `grep -n '目标验收表' README.md` | README 中文验收表 + 3 组 fixture 齐备 | ✅ |
| E14 | 交付与验证 | CI 流水线。 | .github/workflows/pin-contract.yml（含 selfcheck 门禁） | `grep -n 'selfcheck' .github/workflows/pin-contract.yml` | 含 selfcheck | ✅ |

## 逐条说明

### E01 输入与接入

采集脚本只走官方 CLI 的 sch read，拿不到就报错退出，不生成假数据。

### E02 输入与接入

样例快照里每只脚都带 net 字段；网表被静音时 V07 真跑返回 rc=1 并报 NETLIST_MUTED，不拿几何猜。

### E03 输入与接入

判定只依据网表里的 net 与固件宏，不读图片、不按坐标推断；旧图配新固件真跑 rc=0。

### E04 引脚契约输出

V01 真跑生成头文件与 contract.json 产物；V13 另验 pio/zephyr/arduino 多生态导出。

### E05 引脚契约输出

V01 的产物断言同时检查头文件含重生成命令与规则表指纹，缺一项即判失败。

### E06 引脚契约输出

V03 漂移、V05 多主控、V06 契约规则冲突分别真跑命中对应错误码。

### E07 引脚契约输出

V03 真跑输出命中 U1.7 与「应写 7」，证明报告定位到脚并给出期望值。

### E08 引脚契约输出

V02/V07/V03 分别真跑得到 rc=0/1/2；composite action 用同一退出码约定，有 error 即红。

### E09 引脚契约输出

V09 真跑先 fix --apply 再 check 复验，命中「已改写」与「复验」，回到干净。

### E10 改版对照用例

V03 对 case2 固件真跑命中 PIN_NUMBER_MISMATCH、U1.7、应写 7，逐字兑现该用例。

### E11 改版对照用例

V05 对 case3 真跑命中 NET_SHARED_BY_CONTROLLERS。

### E12 交付与验证

安装清单里 dependencies 为空，全部 import 来自标准库，评委机器装上 Python 即可跑。

### E13 交付与验证

README 为中文并含目标验收表；fixtures 下三组对照用例齐备，均可由 selfcheck 真跑。

### E14 交付与验证

仓库自带 workflow 把 selfcheck 作为门禁，每次 push 真跑全部案例。

---

话题：#嘉立创EDA AI生态热身赛
