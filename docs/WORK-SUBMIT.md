# 作品提交材料（立项通过后）

提交入口：赛事页 https://oshwhub.com/activities/ai-hardware-tool-ecosystem ，报名卡片应已变为「提交作品」。

> 2026-12-07 状态：立项已通过（用户确认）。agent 浏览器登录态过期（/api/warmup/* 返回 401），查状态需重新登录。作品提交字段（前端模块 45565 逆向）：project_name / github_url / video_url / project_completion。

## 各字段填法

| 字段 | 填入内容 |
|---|---|
| project_name | pincontract 引脚契约生成器 |
| github_url | https://github.com/wdfdsyhb/pincontract |
| video_url | https://wdfdsyhb.github.io/pincontract/ |
| project_completion | 见下方文本，整段复制 |

## project_completion 完成度描述（约 450 字）

项目已完成全部核心功能开发并在真实工程上端到端验证。gen 子命令通过官方 easyeda CLI 的 sch read 读取原理图快照，生成 board_pins.h 头文件（每个已连接网络一条宏，注释带工程名、图页、快照指纹与重生成命令）、PlatformIO 环境片段和逐脚中文表格；check 子命令扫描固件源码中已有的宏定义并与原理图逐条对照，报出编号漂移、网络改名、多主控争用同一网络等冲突，每条给出文件、行号、宏名、期望值与原因，退出码 0、1、2 可直接接入 CI；fix 子命令对答案唯一的冲突就地改写并保留原代码风格，有歧义的只报不改。

真实环境验证：在嘉立创EDA专业版 V4.1.123（CLI v1.24.0）上对真实工程端到端跑通，采集 22 器件、8 个网络，生成 104 行 board_pins.h。仓库附三组固定用例（干净基线、LED 从 IO4 改接 IO7 后固件未跟进的漂移拦截、双主控冲突）并各带预期输出；191 个单元测试全部通过；GitHub Actions 在每次推送上自动运行，历史全部绿色。

交付物：零依赖命令行工具（纯 Python 标准库实现）、中文 README 与目标验收表、15 幕共 192 秒的中文旁白演示视频（已部署在线播放页）、公开 GitHub 仓库。

已知边界：fix 只改写答案唯一的冲突，有歧义的报出但不改；PCB 侧引脚网络复核与跨页网表增量对账计划作为下一迭代。

## 提交前核对

- [ ] github_url 打开是公开仓库，README 首屏能看懂项目
- [ ] video_url 打开能直接播放（不要求下载）
- [ ] project_name 与立项时一致
- [ ] 提交后 GET /api/warmup/work 应返回记录、work_status 变化
- [ ] 提交按钮只点一次（防 429）