# 下次接着做（2026-12-07 收尾时留）

## 已完成并推送（main = 8688007，CI 全绿）

- `74489f1` 脚名按功能后缀切段后再匹配 / `--list-controllers` 落地 / 多页快照记图页
- `120a544` C10 案例 + 测试数同步 95
- `8688007` 视频脚本补 realnames 一幕，缺文件时降级不崩

本地 `python -X utf8 -m pytest -q` = 95 passed。

## 唯一没做完的一步：重生成演示视频

`demo/video/pincontract-demo.mp4` 还是旧版（4,822,423 字节，12 幕）。
新脚本已经写好（13 幕，多了 realnames），但生成脚本里第二幕要跑真实的
`python capture.py --project pincontract-demo`，那一步依赖 EDA 窗口在线。

当时的阻塞：EDA 打开了工程、窗口标题正常，但连接器没连上 daemon
（`capture.py --health` 报 `✗ connector 没有 EasyEDA 窗口连上 daemon`）。
点 Reconnect 那一步被打断，没跑完。

### 恢复步骤

1. 开 EDA（`D:\tmp\ee\open-demo.ps1`，已经指向 pincontract-demo 工程）
2. 等窗口标题变成 `pincontract-demo | 嘉立创EDA(专业版)`
3. `D:\tmp\ee\shot.ps1` 截图确认画面，再 `D:\tmp\ee\recon2.ps1` 点 EDA Agent → Reconnect
4. `python capture.py --health` 确认 connector 打勾
5. `rm -rf demo/video/voice && python -X utf8 tools/make_demo_video.py demo/video/pincontract-demo.mp4`
6. 校验：`ls -l` 应该比 4,822,423 大；抽帧看第六幕（带后缀脚名）
7. 更新线上：GitHub Pages 与 Release v0.1.0 附件都要换新 mp4
   （Pages 走 git push 自动构建；Release 要 `gh release delete-asset` + `gh release upload --clobber`）

## 备注

- 视频脚本这次改了：`file` 事件目标不存在时跳过而不是整片崩掉，
  `_HDR` 也加了回退。所以即使 EDA 没连上，也能先跑出一版（第二幕会少一段真输出）。
- EDA 进程可能还开着（PID 44352）。
