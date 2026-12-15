# pincontract 错误码百科

check/gen/摄取阶段输出的每个方括号代码都在这里，改版对比（diff/impact）的输出码也收在后面。级别 error 是诊断严重度：
契约与固件阶段的 error 让退出码变成 2；快照摄取的 error 属输入/环境问题，退出码为 1。
warn 和 info 不阻断。

一条命令查全部：`python -m pincontract errors`；查单个：`python -m pincontract errors --code PIN_NUMBER_MISMATCH`。

## 快照摄取

| 代码 | 级别 | 含义 | 怎么处理 |
|---|---|---|---|
| <a id="comp_metadata_changed"></a>[COMP_METADATA_CHANGED](#comp_metadata_changed) | info | 器件元数据（供应商编号/库型号）被补齐或改写，不算换料 | 无需处理；确认不是真换了器件即可 |
| <a id="snapshot_unreadable"></a>[SNAPSHOT_UNREADABLE](#snapshot_unreadable) | error | 读不到快照文件（路径错或权限问题） | 检查 --snapshot 路径与文件权限 |
| <a id="snapshot_not_json"></a>[SNAPSHOT_NOT_JSON](#snapshot_not_json) | error | 快照文件不是合法 JSON | 用 easyeda sch read 重新生成，别手写一半 |
| <a id="snapshot_shape"></a>[SNAPSHOT_SHAPE](#snapshot_shape) | error | 快照顶层不是对象 | 确认导出的是 sch read 的完整 JSON |
| <a id="netlist_flag_invalid"></a>[NETLIST_FLAG_INVALID](#netlist_flag_invalid) | error | netlistAvailable 不是布尔也不是 true/false 字符串 | 用 easyeda 1.25.2 的 sch read 重取 |
| <a id="netlist_muted"></a>[NETLIST_MUTED](#netlist_muted) | error | 网表不可用（netlistAvailable=false），所有脚 net 都是 null | 先看 netlistError 原因，修 EDA 连接后重取快照 |
| <a id="netlist_flag_missing"></a>[NETLIST_FLAG_MISSING](#netlist_flag_missing) | error | 快照缺 netlistAvailable 字段，无法证明网表可信 | 用 easyeda 1.25.2 的 sch read 重取 |
| <a id="duplicate_designator"></a>[DUPLICATE_DESIGNATOR](#duplicate_designator) | error | 同一位号出现在多个 primitiveId 上，身份不明 | 到 EDA 里改掉重复位号再重新抓 |
| <a id="duplicate_designator_no_id"></a>[DUPLICATE_DESIGNATOR_NO_ID](#duplicate_designator_no_id) | error | 同一位号重复出现且两条记录都没有 primitiveId，无法证明是分段导出 | 确认原理图没有重号，或用新版 easyeda 重抓快照 |
| <a id="net_member_ghost"></a>[NET_MEMBER_GHOST](#net_member_ghost) | warn | 网络里的成员脚不在任何器件上，已从契约剔除 | 检查网表是否过期，重新 sch read 取快照 |
| <a id="no_components"></a>[NO_COMPONENTS](#no_components) | error | 快照里没有任何器件，通常是空页或页没加载 | 确认原理图页已加载且非空 |
| <a id="net_pin_desync"></a>[NET_PIN_DESYNC](#net_pin_desync) | error | 快照自相矛盾：器件脚上的网络与 nets[] 成员表对不上（同一份数据里两种说法） | 两份数据谁对不知道，不能挑一份继续算；用 easyeda sch read 重抓快照，仍矛盾就说明导出侧有 bug |

## 固件扫描

| 代码 | 级别 | 含义 | 怎么处理 |
|---|---|---|---|
| <a id="firmware_path_missing"></a>[FIRMWARE_PATH_MISSING](#firmware_path_missing) | error | 固件路径不存在，后续校验未执行 | 检查 --firmware 指的路径 |
| <a id="firmware_no_source"></a>[FIRMWARE_NO_SOURCE](#firmware_no_source) | error | 目录里没有可扫的源码（.h/.hh/.hpp/.c/.cc/.cpp/.inc/.ino/.cxx/.hxx） | 指到真正的固件源码目录 |
| <a id="firmware_no_pins"></a>[FIRMWARE_NO_PINS](#firmware_no_pins) | error | 扫到了源码但认出 0 个引脚宏 | 检查宏名写法是否符合 pincontract gen 的命名，或换到正确目录 |
| <a id="firmware_unreadable"></a>[FIRMWARE_UNREADABLE](#firmware_unreadable) | error | 文件读不到（权限或路径问题） | 检查文件权限 |
| <a id="firmware_empty"></a>[FIRMWARE_EMPTY](#firmware_empty) | error | 文件是空的 | 空文件先删掉或填内容 |
| <a id="firmware_binary"></a>[FIRMWARE_BINARY](#firmware_binary) | error | 文件含 NUL 字节，看起来是二进制 | 别把编译产物当源码传 |
| <a id="firmware_encoding"></a>[FIRMWARE_ENCODING](#firmware_encoding) | error | 文件编码无法解码为文本 | 转成 UTF-8 再跑 |

## 契约生成

| 代码 | 级别 | 含义 | 怎么处理 |
|---|---|---|---|
| <a id="header_not_found"></a>[HEADER_NOT_FOUND](#header_not_found) | error | 快照里没有找到对外排针/连接器，排针契约无从生成 | 确认快照抓的是载板/扩展板这一页；排针封装名要带 HDR-/CONN-TH/PZ254 这类特征，或用 --port 显式指定位号 |
| <a id="header_no_signal"></a>[HEADER_NO_SIGNAL](#header_no_signal) | warn | 排针上只有电源和地，一个信号网络都没有 | 确认这份快照是载板/扩展板的信号页；若确实是电源排针，可忽略 |
| <a id="family_uncovered"></a>[FAMILY_UNCOVERED](#family_uncovered) | warn | 主控不在规则表任何家族里，引脚名到固件脚号全部落到未解析，不会猜 | 在规则表给这个家族补一条 familyRules（match.pinName + gpio），或忽略这条提示、手写脚号 |
| <a id="polarity_conflict"></a>[POLARITY_CONFLICT](#polarity_conflict) | warn | 同一网络上的单向器件接法相反，拓扑既推得出高有效也推得出低有效，极性无法唯一确定 | 核对同一网络 LED/二极管的阳极阴极方向与限流电阻；改原理图消除矛盾后重抓快照 |
| <a id="no_controller"></a>[NO_CONTROLLER](#no_controller) | error | 快照里没识别出主控 MCU，无从生成契约 | 检查快照，或用 --controller 显式指定位号 |
| <a id="controller_without_pins"></a>[CONTROLLER_WITHOUT_PINS](#controller_without_pins) | error | 主控进了契约但名下 0 只脚，契约是空壳 | 检查该器件的脚号是否为空，或换 --controller 位号 |
| <a id="controller_not_found"></a>[CONTROLLER_NOT_FOUND](#controller_not_found) | error | --controller 指定的位号不在快照里 | 核对位号拼写 |
| <a id="controller_forced"></a>[CONTROLLER_FORCED](#controller_forced) | info | 位号没被自动识别为主控，但被 --controller 强制纳入 | 确认这个位号确实是主控 |
| <a id="component_without_designator"></a>[COMPONENT_WITHOUT_DESIGNATOR](#component_without_designator) | warn | 器件没有位号，已从契约中排除 | 到 EDA 里补位号 |
| <a id="duplicate_component_merged"></a>[DUPLICATE_COMPONENT_MERGED](#duplicate_component_merged) | warn | 同一 primitiveId 的分段记录按脚号合并 | 确认脚号没冲突 |
| <a id="pin_without_number"></a>[PIN_WITHOUT_NUMBER](#pin_without_number) | warn | 脚没有编号，已从契约中排除 | 到 EDA 里补脚号 |
| <a id="reserved_pin_used"></a>[RESERVED_PIN_USED](#reserved_pin_used) | warn | 保留脚被当普通信号用 | 到 EDA 里改接到可分配脚 |
| <a id="multi_controller_pin_on_net"></a>[MULTI_CONTROLLER_PIN_ON_NET](#multi_controller_pin_on_net) | error | 网络同时挂了多个不同主控的脚 | 拆线，或明确其中一个是输入或高阻 |
| <a id="same_controller_loopback"></a>[SAME_CONTROLLER_LOOPBACK](#same_controller_loopback) | warn | 同一主控的两个脚短接在同一网络 | 确认是有意回环还是接错 |
| <a id="duplicate_firmware_pin"></a>[DUPLICATE_FIRMWARE_PIN](#duplicate_firmware_pin) | error | 同一个固件引脚号被两个网络占用 | 检查原理图上该脚的连线 |
| <a id="dangling_signal"></a>[DANGLING_SIGNAL](#dangling_signal) | warn | 网络只接主控脚，没接任何外围器件 | 补外围或确认是预留 |
| <a id="header_port_not_recognized"></a>[HEADER_PORT_NOT_RECOGNIZED](#header_port_not_recognized) | warn | --port 显式指定的位号，封装/位号不像排针（自定义连接器、非标封装），按你指定的当排针处理 | 确认这个连接器确实是对外接口；不想它进契约就不用 --port 指定 |

## 固件校验

| 代码 | 级别 | 含义 | 怎么处理 |
|---|---|---|---|
| <a id="firmware_conditional_define"></a>[FIRMWARE_CONDITIONAL_DEFINE](#firmware_conditional_define) | warn | 宏定义落在 #if/#ifdef 分支里且分支求不出来，无法判定哪条生效 | 用 --define KEY=VAL 指定活动分支后重跑；或把分支定义挪到独立头文件 |
| <a id="firmware_pin_duplicate"></a>[FIRMWARE_PIN_DUPLICATE](#firmware_pin_duplicate) | error | 固件引脚号被指向不同网络的多个宏占用 | 给其中一个宏换脚 |
| <a id="pin_number_mismatch"></a>[PIN_NUMBER_MISMATCH](#pin_number_mismatch) | error | 固件写的引脚号和原理图对不上 | 按 fix 建议的编号改，或 pincontract fix --apply |
| <a id="firmware_pin_unresolved"></a>[FIRMWARE_PIN_UNRESOLVED](#firmware_pin_unresolved) | warn | 这只脚该由固件认领，但规则表没把脚名换算成固件引脚号，无法判断对错 | 在 pin-rules.json 的 familyRules 补一条覆盖该脚名的 match.pinName；补上之前不做自动修复 |
| <a id="pin_not_in_schematic"></a>[PIN_NOT_IN_SCHEMATIC](#pin_not_in_schematic) | warn | 原理图上没有这个固件引脚号 | 确认这个宏是不是多余的 |
| <a id="pin_spare_stale"></a>[PIN_SPARE_STALE](#pin_spare_stale) | warn | 头文件把已接网络的脚当成空闲脚，头文件旧了 | 重新 gen 头文件 |
| <a id="firmware_pin_on_reserved"></a>[FIRMWARE_PIN_ON_RESERVED](#firmware_pin_on_reserved) | error | 固件脚接在原理图的保留脚上 | 改接到可分配脚 |
| <a id="firmware_pin_on_spare"></a>[FIRMWARE_PIN_ON_SPARE](#firmware_pin_on_spare) | warn | 宏对不上任何网络且指向空闲脚，老版本这里完全静默 | 确认是有意借用空闲脚（注释说明），否则换宏名或换脚 |
| <a id="pin_is_module_pad"></a>[PIN_IS_MODULE_PAD](#pin_is_module_pad) | error | 把模块焊盘号当成 MCU IO 号写进固件 | 按 fix 建议写模块侧的脚名 |
| <a id="net_shared_by_controllers"></a>[NET_SHARED_BY_CONTROLLERS](#net_shared_by_controllers) | error | 网络同时挂多个主控脚，固件不能各自当输出驱动 | 拆线或明确输入或高阻 |
| <a id="net_not_in_schematic"></a>[NET_NOT_IN_SCHEMATIC](#net_not_in_schematic) | error | 宏名指向的网络在原理图里不存在 | 核对网络名或补线 |
| <a id="macro_missing_for_net"></a>[MACRO_MISSING_FOR_NET](#macro_missing_for_net) | error | 原理图的网络在固件里没有对应宏 | 补宏或 gen 后复制定义 |
| <a id="signal_missing_in_firmware"></a>[SIGNAL_MISSING_IN_FIRMWARE](#signal_missing_in_firmware) | info | 原理图信号已接主控，固件里没对应宏 | 确认是否要补宏 |
| <a id="duplicate_macro_across_files"></a>[DUPLICATE_MACRO_ACROSS_FILES](#duplicate_macro_across_files) | warn | 同一个引脚宏在多个文件里各定义了一次，哪个生效取决于 include 顺序 | 确认只有一个真值：把其余的删掉或改名；多板工程请把各自的引脚宏放到不同前缀下 |

## 图板对账

| 代码 | 级别 | 含义 | 怎么处理 |
|---|---|---|---|
| <a id="pcb_capture_failed"></a>[PCB_CAPTURE_FAILED](#pcb_capture_failed) | error | PCB 实测网络抓取失败，第三层对账没跑 | 检查 capture --with-pcb 与 EDA 连接 |
| <a id="pcb_net_missing_in_board"></a>[PCB_NET_MISSING_IN_BOARD](#pcb_net_missing_in_board) | error | 原理图网络在 PCB 上不存在 | 改图后重新导入网表到板 |
| <a id="pcb_pin_swapped"></a>[PCB_PIN_SWAPPED](#pcb_pin_swapped) | error | 同一网络在原理图和 PCB 上的脚位不一致 | 核对两端焊盘编号体系 |
| <a id="pcb_pad_number_differs"></a>[PCB_PAD_NUMBER_DIFFERS](#pcb_pad_number_differs) | info | 位号一致但焊盘号与原理图脚号不同 | 确认模块的编号映射 |
| <a id="pcb_net_member_mismatch"></a>[PCB_NET_MEMBER_MISMATCH](#pcb_net_member_mismatch) | error | 网络的连接成员图板不一致 | 逐脚核对并同步两端 |
| <a id="pcb_extra_mechanical_pad"></a>[PCB_EXTRA_MECHANICAL_PAD](#pcb_extra_mechanical_pad) | info | 板上网络多出的机械焊盘（安装孔/无网络脚），不算连接差异 | 无需处理；确认真连接则回原理图补画后重导网表 |
| <a id="pcb_extra_test_pad"></a>[PCB_EXTRA_TEST_PAD](#pcb_extra_test_pad) | info | 板上网络多出的测试点/基准点焊盘（TP/FT/FID），不算连接差异 | 无需处理；确认真连接则回原理图补画后重导网表 |
| <a id="pcb_net_missing_in_schematic"></a>[PCB_NET_MISSING_IN_SCHEMATIC](#pcb_net_missing_in_schematic) | warn | PCB 上的网络在原理图里没有 | 检查板层孤立线或改板痕迹 |

## 改版对比

| 代码 | 级别 | 含义 | 怎么处理 |
|---|---|---|---|
| <a id="comp_added"></a>[COMP_ADDED](#comp_added) | info | 改版后新增了这个位号的器件 | 确认新器件是否需要固件改动（驱动、初始化、供电时序） |
| <a id="comp_removed"></a>[COMP_REMOVED](#comp_removed) | info | 改版后这个位号的器件没了 | 把固件里对它的引用删掉，避免编过但运行时空指针 |
| <a id="comp_replaced"></a>[COMP_REPLACED](#comp_replaced) | warn | 位号没变但器件换了身份（封装、器件类型或真名换真名），固件按旧器件写的驱动参数作废 | 核对新器件的引脚定义与驱动参数；光比网络名会得出「完全一致」，不报这条就会漏 |
| <a id="pin_added"></a>[PIN_ADDED](#pin_added) | info | 改版后这只脚是新出现的 | 确认固件里是否有对应初始化 |
| <a id="pin_removed"></a>[PIN_REMOVED](#pin_removed) | warn | 改版后这只脚没了（原来接某个网络，或原来悬空） | 把固件里对它的引用删掉 |
| <a id="pin_net_changed"></a>[PIN_NET_CHANGED](#pin_net_changed) | warn | 这只脚接的网络变了（换网络、新接、或变成悬空） | 按新网络改固件引脚宏；impact 会把受影响的宏列出来 |
| <a id="unattributed"></a>[UNATTRIBUTED](#unattributed) | info | 这条冲突找不到对应的改版条目（可能是固件侧自己改的，或改版只动了 PCB） | 对照冲突原文人工确认；不是工具漏算，是这次改版确实没解释它 |

## 电气规则

| 代码 | 级别 | 含义 | 怎么处理 |
|---|---|---|---|
| <a id="erc_led_no_resistor"></a>[ERC_LED_NO_RESISTOR](#erc_led_no_resistor) | warn | LED 两端网络都没接限流电阻 | 在 LED 与其中一端网络之间串一只限流电阻（如 1k） |
| <a id="erc_i2c_no_pullup"></a>[ERC_I2C_NO_PULLUP](#erc_i2c_no_pullup) | warn | I2C 的 SDA/SCL 网络上找不到到正电源轨的上拉电阻 | 给该网络加一只 4.7k 上拉到 3V3（或主控 IO 电平对应的电源轨） |
| <a id="erc_key_no_pull"></a>[ERC_KEY_NO_PULL](#erc_key_no_pull) | warn | 按键网络既没有上拉也没有下拉电阻，悬空时电平不确定 | 给该网络加一只 10k 上拉到 3V3，或启用主控内部上拉并在固件里写明 |
| <a id="erc_rail_voltage_mismatch"></a>[ERC_RAIL_VOLTAGE_MISMATCH](#erc_rail_voltage_mismatch) | error | 器件电源脚标称电压与所接电源轨不一致 | 核对器件的供电范围；3.3V 器件接到 5V 轨需要降压或换 3.3V 轨 |

## 一条特殊规则

契约阶段的问题进入 check 报告时会加 CONTRACT_ 前缀，比如 MULTI_CONTROLLER_PIN_ON_NET
报成 CONTRACT_MULTI_CONTROLLER_PIN_ON_NET。这类问题在契约生成阶段就判出来了，
与固件和 PCB 都无关。
