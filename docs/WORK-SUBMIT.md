# 作品提交材料（立项通过后）

> 2026-12-07 已提交（用户确认，docs/SUBMIT.md 有提交记录）。下面两个版本的完成度描述并存：已提交版按当时口径存档不改字；更新稿是当前事实，供后续补交材料或评审参考。

提交入口：赛事页 https://oshwhub.com/activities/ai-hardware-tool-ecosystem ，报名卡片应已变为「提交作品」。

> 2026-12-07 状态：立项已通过（用户确认）。agent 浏览器登录态过期（/api/warmup/* 返回 401），查状态需重新登录。作品提交字段（前端模块 45565 逆向）：project_name / github_url / video_url / project_completion。

## 各字段填法

| 字段 | 填入内容 |
|---|---|
| project_name | pincontract 引脚契约生成器 |
| github_url | https://github.com/wdfdsyhb/pincontract |
| video_url | https://wdfdsyhb.github.io/pincontract/ |
| project_completion | 见下方文本，整段复制 |

## project_completion 完成度描述

### 2026-12-07 已提交版本（存档，当时口径）

项目已完成全部核心功能开发并在真实工程上端到端验证。gen 子命令通过官方 easyeda CLI 的 sch read 读取原理图快照，生成 board_pins.h 头文件（每个已连接网络一条宏，注释带工程名、图页、快照指纹与重生成命令）、PlatformIO 环境片段和逐脚中文表格；check 子命令扫描固件源码中已有的宏定义并与原理图逐条对照，报出编号漂移、网络改名、多主控争用同一网络等冲突，每条给出文件、行号、宏名、期望值与原因，退出码 0、1、2 可直接接入 CI；fix 子命令对答案唯一的冲突就地改写并保留原代码风格，有歧义的只报不改。

真实环境验证：在嘉立创EDA专业版 V4.1.123（CLI v1.24.0）上对真实工程端到端跑通，采集 22 器件、8 个网络，生成 104 行 board_pins.h。仓库附三组固定用例（干净基线、LED 从 IO4 改接 IO7 后固件未跟进的漂移拦截、双主控冲突）并各带预期输出；208 个单元测试全部通过；GitHub Actions 在每次推送上自动运行，历史全部绿色。

交付物：零依赖命令行工具（纯 Python 标准库实现）、中文 README 与目标验收表、15 幕共 192 秒的中文旁白演示视频（已部署在线播放页）、公开 GitHub 仓库。

已知边界：fix 只改写答案唯一的冲突，有歧义的报出但不改；PCB 侧引脚网络复核与跨页网表增量对账计划作为下一迭代。

### 2026-12-12 更新稿（当前口径，若后续可改提交或作评审参考）

项目已完成全部核心功能开发并在真实工程上端到端验证。gen 读取官方 easyeda CLI 的 sch read 快照，生成 board_pins.h 头文件、PlatformIO 片段与逐脚中文表格；check 反向扫描固件宏与原理图逐条对照，覆盖编号漂移、网络改名、多主控争用、保留脚误用、空闲脚误用等 69 类诊断码，退出码 0/1/2 可直接接入 CI；fix 对答案唯一的冲突就地改写或给出补丁预览，有歧义的只报不改；impact 在改版前后的两份快照间做增量对账，只报真正新增或消失的差异，配合 --baseline 冻结历史漂移，改版评审不再被几百条旧账淹没。

真实验证：嘉立创EDA专业版 4.1.123（CLI v1.25.2）真实工程端到端跑通；支持单页与多页原理图（跨页同名器件自动并脚、身份冲突即报错），PCB 侧引脚网络复核与跨页网表增量对账已实现并配真实三页工程案例；1012 个单元测试全部通过；DeepSeek、通义千问、豆包、GLM 四家模型兼容性验证全部通过；GitHub Actions 多平台矩阵与端到端流程全绿。

交付物：零依赖命令行工具（纯 Python 标准库）、中文 README 与目标验收表、验收自检与立项自证报告、HTML 统计看板、20 幕共 4 分 31 秒中文旁白演示视频（在线播放页）、公开 GitHub 仓库。

已知边界：fix 只改答案唯一的冲突；zephyr overlay 已支持 gpios = <&gpioN M GPIO_ACTIVE_*> 这类 DTS 属性写法，但验证层只做符号级 C 语法门禁（抽 include 与 GPIO_ACTIVE_* 符号配桩头编译），不跑 west build、不校验 DTS 语法与 binding。

## 提交前核对

- [ ] github_url 打开是公开仓库，README 首屏能看懂项目
- [ ] video_url 打开能直接播放（不要求下载）
- [ ] project_name 与立项时一致
- [ ] 提交后 GET /api/warmup/work 应返回记录、work_status 变化
- [ ] 提交按钮只点一次（防 429）