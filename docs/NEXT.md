# 当前状态（2026-12-08 更新）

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
每条对应评审里的一项。文档口径（版本 0.3.0 / 测试数 157 / 成片 15 幕 192 秒）已统一。

## 视频已重录并上线（当时 main = 2373b39，CI 两条 success）

`demo/video/pincontract-demo.mp4` = 5,366,130 字节，时长 192.25s，4614 帧，15 幕。
上一版是 4,822,423 字节 / 12 幕，本版的两幕接了真实 EDA 工程：

- 第一幕「链路检查」：真实 `capture.py --health` 输出，health JSON 里有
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
python capture.py --project pincontract-demo --header board_pins.h
```

## 完整重录流程（要再录一遍时照这个走）

1. 开 EDA：`D:\tmp\ee\open-demo.ps1`（已指向 pincontract-demo 工程），等标题出现工程名
2. `D:\tmp\ee\shot.ps1` 截图确认窗口在
3. `$env:CLICK_X=873; $env:CLICK_Y=16; D:\tmp\ee\clickdpi.ps1` 开 EDA Agent 菜单
4. `$env:CLICK_X=897; $env:CLICK_Y=80; D:\tmp\ee\clickdpi.ps1` 点 Reconnect
5. `easyeda health` 确认 `windows` 数组非空
6. `python capture.py --health` 五项全 ok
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
