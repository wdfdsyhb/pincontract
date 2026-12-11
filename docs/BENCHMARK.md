# 性能基准

`tools/benchmark.py` 用标准库生成大网表快照，真跑 `gen` 和 `check` 子进程计时。
报告里的耗时全部来自实测，不写死；数字随机器和 Python 版本变化。

## 跑法

在项目根目录执行：

```
python tools/benchmark.py --sizes 100,500,2000
```

指定重复次数，并把报告写到文件：

```
python tools/benchmark.py --sizes 100,500,2000 --repeat 5 --out out/_agent_benchmark/report.md
```

## 参数

- `--sizes`：逗号分隔的信号数，默认 `100,500,2000`。
- `--repeat`：每个规模每道工序跑几次，取中位数，默认 3。
- `--out`：Markdown 报告写入路径；省略时只打印到终端。

## 输出

一张 Markdown 表，四列：信号数、器件数、gen 耗时（秒）、check 耗时（秒）。
器件数含 1 个主控和按信号数四分之一补的电阻，随规模增长。

## 计时方法

每个规模先在临时目录生成一份 EasyEDA `sch read` 形状的快照：1 个 ESP32 主控，
N 个 IO 信号网络，外加 N/4 个电阻。然后依次起两个子进程：

- `gen`：`python -m pincontract gen <快照> -o <头文件> --json <契约>`
- `check`：`python -m pincontract check <快照> --firmware <上一步头文件>`

用 `time.perf_counter()` 量墙钟时间，重复 `--repeat` 次取中位数。
快照放在系统临时目录，跑完自动清理，仓库不留中间文件。

## 注意

- 耗时受 CPU、磁盘、系统负载影响，换机器要重跑，别直接抄旧数字。
- 子进程退出码异常（gen 非 0、check 不在 0/2）会直接报错，避免把瞬间失败当成绩。
- 全程零依赖，只需要 Python 3 标准库。
