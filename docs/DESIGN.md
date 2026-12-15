# 设计说明

写给要改这套工具的人：数据怎么流、规则表怎么扩、哪些判断为什么这么做。

## 数据流

```
python -m pincontract capture --project X --out snapshot.json
  |  { components[], nets[], floatingPins[], netlistAvailable, check }
  v
pincontract/ingest.py   load_snapshot()
  |  守卫：netlistAvailable / 重复位号 / 空工程 / 读不了
  v
Snapshot  (model.py)
  |  Component.pins[] 每只脚已带 net；Net.pins[] 是 "U1.5" 形式
  +-> roles.py      classify_pin()  -> power / ground / reserved / gpio / spare / unknown
  +-> contract.py   build_contract()
  |     + Controller[]  逐脚：net / role / firmwarePin / assignable / spare / reservedReason
  |     + Signal[]      按网络聚合，带端点与方向线索（来自 rules.directionHints）
  |     + Issue[]       生成阶段就违反约束的项
  |     + unresolved[]  规则推不出编号的脚（不猜）
  v
Contract
  +-> emit/c_header.py  render_header / render_platformio / render_markdown
  +-> lint.py           check(contract, firmware_pins) -> Conflict[]
        +-> fix.py      plan(conflicts) -> Patch[]  （只改能确定的编号）
```

`Contract` 是唯一的中介物。`gen` 从 Snapshot 造 Contract，`check` 用 Contract 比对固件，`render` 从已存盘的 Contract JSON 重建对象再渲染。三条路都不重算规则。

## 引脚角色的六种取值

| 角色 | 含义 | assignable | spare |
|---|---|---|---|
| `power` | 接电源轨（+3V3 / VCC / VBUS…） | 否 | 否 |
| `ground` | 接地 | 否 | 否 |
| `reserved` | 固定功能脚（EN/BOOT/USB/XTAL/SWD…），或规则表点名禁用的脚 | 否 | 否 |
| `gpio` | 接了信号的通用 IO | 是 | 否 |
| `spare` | 脚名是通用 IO 但**当前没接网络** | 否 | 是 |
| `unknown` | 既不接网络、脚名也不是 IO 命名 | 否 | 否 |

`spare` 是这套工具里唯一一个特意加的角色，理由是：把没接东西的 IO 归到 `locked`，等于告诉固件工程师"这些脚不许动"，而实际上它们是改板时最该优先派活的地方。但也不能归到 `assignable`——它当前确实没连任何东西，生成 `BOARD_U1_<NET>` 宏名时没有网络名可用。所以单列一类，输出成 `BOARD_U1_SPARE_IO6`。

## 规则表怎么扩

`fixtures/pin-rules.json` 三段，都是数组，按顺序匹配。

### familyRules —— 脚名到固件编号的推导

```json
{
  "id": "stm32-pa-pk",
  "match": { "pinName": "^P([A-K])(\\d{1,2})$" },
  "gpio": "P$1$2",
  "evidence": "ST 等 Cortex-M 符号用 PA0..PK15 命名"
}
```

`match.pinName` 是正则；`gpio` 是模板，`$1` `$2` 按捕获组替换。匹配不上任何规则就进 `unresolved`，固件编号留空。

加新系列举例：ESP32-C6 的 IO 命名与 S3 一致，不需要加；GD32 的 `PA0` 已被 `stm32-pa-pk` 覆盖。真要加的是那些用了非标准命名的库，比如某些国产 MCU 把脚名写成 `GPIOA_0`：

```json
{
  "id": "gpioa-underscore",
  "match": { "pinName": "^GPIO([A-K])_(\\d{1,2})$" },
  "gpio": "P$1$2",
  "evidence": "某某库符号命名习惯（写清楚出处，别凭印象）"
}
```

`evidence` 字段不是装饰。评审和后来的维护者靠它判断这条规则可信不可信。写"常见写法"等于没写。

### reservedPins —— 不许固件驱动的脚

```json
{ "pattern": "^IO(0|2|4|5|12|15)$", "family": "espressif", "reason": "ESP32 strap 脚…" }
```

`pattern` 匹配脚名，`family` 是可选过滤（匹配器件 `name` 里的关键词，如 `esp32s3-n8r8` 只对 N8R8 模组生效——普通 S3 的 IO26 是可用的，N8R8 内部接了 Flash）。

这一段的语义是"这只脚不许当普通 IO 用"，命中后角色强制为 `reserved`，且 `check` 会对指向它的固件宏报 `FIRMWARE_PIN_ON_RESERVED`。

`reason` 会直接进头文件注释和报告，写给固件工程师看，不是写给工具看。

### directionHints —— 方向线索

```json
{ "netPattern": "(?i)(^|_)(LED|BACKLIGHT)(_|$)", "direction": "output", "confidence": "hint" }
```

只影响 `Signal.direction` 字段和生成的表格，**不参与任何判定**。`confidence` 标它的来源：内置方向线索由规则表给出，记 `rule`；没有命中任何线索的记 `none`。它仍然只是方向线索——`I2C_SDA` 到底是输入还是输出取决于外设模式——所以只用来填表格，绝不能让它变成错误。

## check 的判定顺序

逐条宏过。顺序决定报哪个错，改顺序会改报告。

1. **先聚合意图**：`_macro_to_net` 把宏名映射到网络（四级匹配：全等 → 去 `_GPIO/_PIN/_NUM/_IO/_ID/_NO` 后缀 → 自定义前缀后缀）。
2. **同一只脚被多个宏占用**：只有当这些宏指向**不同网络**时才报 `FIRMWARE_PIN_DUPLICATE`。`GPIO_NUM_5` 与 `(gpio_num_t)5` 都是 5、都指 BUTTON，这是别名不是冲突。
3. **逐宏比对**：
   - 宏名映射到了网络、且该网络挂多只主控脚 → `NET_SHARED_BY_CONTROLLERS`，然后跳过脚号比对——脚号对不对是次要问题，短接才是要命的
   - 网络存在、脚号对不上 → 先查是不是焊盘号误用（`PIN_IS_MODULE_PAD`），否则 `PIN_NUMBER_MISMATCH`
   - 网络存在、脚号对得上、但脚是锁定角色 → `FIRMWARE_PIN_ON_RESERVED`（error）
   - 宏名映射不到网络、但带可识别位号前缀 → `NET_NOT_IN_SCHEMATIC`（error，抓笔误）
   - 宏名映射不到网络、脚号在原理图里 → 锁定角色给 warn，脚号不存在给 `PIN_NOT_IN_SCHEMATIC`（warn）
4. **原理图有、固件没有** → `SIGNAL_MISSING_IN_FIRMWARE`（info）。跳过两侧全是锁定脚的网络——EN/BOOT/USB 本来就不该有固件宏。

第 4 步跳过锁定网络是踩过坑加的：一开始每条板子刷十几条"USB_D- 信号缺失"，没人会看完，等于把真问题埋在噪音里。

## 头文件的口径

生成的 `board_pins.h` 分四段，各有各的读者：

1. **溯源 banner** —— 给评审和维护者。哪份快照（sha16）、哪份规则（sha16）、什么时间、两条重生成命令。
2. **信号脚** —— 给固件。`BOARD_U1_LED_CTRL 4` 加 `_NET "LED_CTRL"`。编号是裸数字（ESP32 的 IO 号就是这样用的），`PA5` 这类给字符串。
3. **空脚段** —— 给改板的人。`BOARD_U1_SPARE_IO6 6`，一眼看出哪些脚还能派活。
4. **锁定段** —— 只给有编号的脚出宏（USB_D- 和 USB_D+ 归一化后同名，加脚号后缀去重成 `LOCKED_USB_D` / `LOCKED_USB_D_20`），没编号的（EN、GND、TXD0）只出注释。

去重是必要的：宏名由网络名生成，`USB_D-` 和 `USB_D+` 去符号后都是 `USB_D`，不去重就是两个同名 `#define`，编译器直接报重复定义。

## 为什么 fix 只改编号

`PIN_NUMBER_MISMATCH` 和 `PIN_IS_MODULE_PAD` 的答案是唯一的——原理图说该写几，就是几。改这一处不引入新判断。

`NET_NOT_IN_SCHEMATIC` 不自动改，因为答案有两个方向：可能是宏名拼错（改宏名），也可能是原理图漏了这根线（改图）。工具猜一个，就把"这里有分歧"这个信息抹掉了。

改写时保留原风格：原来是 `GPIO_NUM_5` 就改 `GPIO_NUM_7`，原来 `(gpio_num_t)5` 就改 `(gpio_num_t)7`，原来 `"PA5"` 就改 `"PB3"`，原来带 u 后缀还带 u。这些写法各有各的上下文（ESP-IDF 习惯、裸寄存器、字符串给某些框架），统一成一种会破坏别处的编译。

## 已知限制

- `sch read` 返回的 `componentType` 不足以区分"主控"和"普通 IC"。`is_mcu()` 走八步判据：先排除连接器/排针/占位符与纯调试器，再用 IO 命名脚硬证据判主控（`io_like >= 4` 且 `io_like * 2 >= pin_count`），真 IC 封装 + 脚数 ≥20 + 至少 2 个 IO 命名脚也判是；名字带开发板/评估板则硬否；其余才用名称强弱词加真实封装兜底。理论上仍可能把大号 IO 扩展芯片误判成主控，真遇到时正确做法是给规则表加黑名单，不是放宽 `is_mcu`。
- 固件侧的读取不只有 `#define`。现在认这几类写法，各有 fixture 与用例：
  - `#define X 4` / `#define X "PA5"` / `#define X GPIO_NUM_4` / `#define X (gpio_num_t)4`
  - C/C++ 常量声明：`const uint8_t X = 4;`、`constexpr int X = 5;`、`static const int X = 8;`
  - Keil C51 位声明：`sbit X = P1^0;`
  - 设备树：`gpios = <&gpio0 7 GPIO_ACTIVE_HIGH>;`（Zephyr overlay / dts，配 `--firmware` 一起扫）

  仍然读不到的：`enum` 枚举、结构体/数组批量定义、宏里再套宏的间接层、运行时算出来的引脚。
  这些不会被猜成某个编号——它们进 `unresolved` 或直接不入表，报告里留痕而不是静默变绿。
  加新方言的做法：在 `pincontract/lint.py` 加一条 `_XXX_DECL` 正则与对应的形态归一，
  然后在 `tests/` 里配一份 `fixtures/firmware/<方言名>/app_pins.h` 与一条断言。
- 多主控板上"哪只脚属于哪个主控"靠 `is_mcu`；某只主控没被识别时它的脚会进 `unresolved` 而不是被静默忽略——这是有意的，宁可让人看一眼。