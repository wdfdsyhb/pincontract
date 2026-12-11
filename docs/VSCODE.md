# VS Code 集成

pincontract 的 VS Code 配置在 `.vscode/` 下，提供两个任务。它们通过 VS Code 的 Tasks 运行，不需要装插件。

## 准备

在项目根目录打开 VS Code，确认终端里能跑通：

```bash
python -m pincontract --version
```

两条任务都从项目根目录执行命令。如果 VS Code 打开的不是仓库根目录，先在终端 `cd` 到项目根，或调整命令里的相对路径。

## pincontract-check

用固件里的宏反查原理图，把引脚漂移输出到 Problems 面板。

1. 按 `Ctrl+Shift+P`，输入 `Tasks: Run Task`，回车。
2. 选 `pincontract-check`。
3. 按提示输入两个参数：原理图快照 JSON 路径、固件目录。已有默认值，直接回车会用 `fixtures/case2-esp32s3-repin.json` 和 `fixtures/firmware/esp32s3-drift`。
4. 终端输出差异列表，Problems 面板出现对应条目。

命令原形：

```bash
python -m pincontract check <snapshot> --firmware <dir>
```

退出码沿用 CLI 约定：0 表示无 error，1 表示输入或扫描失败，2 表示分析完成但有 error 级差异。Tasks 会把非零退出码标成失败，这是预期行为。

## 自定义 problem matcher

`pincontract check` 的每行差异长这样：

```text
  [ERROR] PIN_NUMBER_MISMATCH        app_pins.h:7             BOARD_U1_LED_CTRL 指向网络 LED_CTRL，原理图上该网络挂在 U1.7（脚名 IO7，应写 7），固件写的是 4
  [WARN ] FIRMWARE_PIN_ON_RESERVED   app_pins.h:13            APP_EN_AS_GPIO=3 指向原理图的 U1.23（未接网络），该脚角色是 spare
```

字段依次是：级别、代码、文件名:行号、说明。级别固定占 5 个字符宽，所以 WARN 和 INFO 后面各补一个空格。

matcher 定义了三个独立条目，分别匹配一种级别前缀。每个条目的正则和 severity 对应关系：

| 级别前缀 | 正则 | severity |
|---|---|---|
| `[ERROR]` | `^\s+\[ERROR\]\s+(\S+)\s+(\S+):(\d+)\s+(.*)$` | error |
| `[WARN ]` | `^\s+\[WARN\s\]\s+(\S+)\s+(\S+):(\d+)\s+(.*)$` | warning |
| `[INFO ]` | `^\s+\[INFO\s\]\s+(\S+)\s+(\S+):(\d+)\s+(.*)$` | info |

捕获组 1 是代码，2 是文件名，3 是行号，4 是说明。severity 写在每个 matcher 的顶层：VS Code 的 `ProblemPattern.severity` 收的是捕获组编号，字符串级别要放在 `ProblemMatcher.severity`。

三个条目必须分开写。VS Code 的 `pattern` 数组表示一条问题跨多行顺序匹配，不是「任选一条」，把三种级别塞进同一个数组会导致一条都匹配不上。拆成三个 matcher 后，每个 matcher 各自扫描输出，互不干扰。

完整定义保存在 `.vscode/pincontract-problem-matcher.json`，是三个 matcher 的数组，可整段粘到扩展的 `contributes.problemMatchers`。VS Code 的 Tasks 不会自动加载这个独立 JSON，所以 `tasks.json` 里内联了同一套定义。改正则时两处一起改，否则任务实际用的还是旧规则。

`fileLocation` 用 `autoDetect`：输出里只有文件名（如 `app_pins.h`），VS Code 会在工作区里查找同名文件，找到后点击问题条目能跳到对应行。

## pincontract-selfcheck

跑验收自检，把 Markdown 报告写到 `out/selfcheck.md`。

```bash
python -m pincontract selfcheck -o out/selfcheck.md
```

同样从 `Tasks: Run Task` 里选 `pincontract-selfcheck`。这条任务不解析问题行，结果看终端输出和报告文件。
