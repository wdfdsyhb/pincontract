# pincontract 错误码百科

check/gen 输出的每个方括号代码都在这里。级别 error 会让退出码变成 2，
warn 和 info 不阻断；1 只留给输入或环境问题（比如固件路径写错）。

一条命令查全部：`python -m pincontract errors`；查单个：`python -m pincontract errors --code PIN_NUMBER_MISMATCH`。

## 固件扫描

| 代码 | 级别 | 含义 | 怎么处理 |
|---|---|---|---|
| [FIRMWARE_PATH_MISSING](#firmware_path_missing) | error | 固件路径不存在，后续校验未执行 | 检查 --firmware 指的路径 |
| [FIRMWARE_NO_SOURCE](#firmware_no_source) | error | 目录里没有 .h/.hpp/.c/.cpp 源码 | 指到真正的固件源码目录 |
| [FIRMWARE_UNREADABLE](#firmware_unreadable) | error | 文件读不到（权限或路径问题） | 检查文件权限 |
| [FIRMWARE_EMPTY](#firmware_empty) | error | 文件是空的 | 空文件先删掉或填内容 |
| [FIRMWARE_BINARY](#firmware_binary) | error | 文件含 NUL 字节，看起来是二进制 | 别把编译产物当源码传 |
| [FIRMWARE_ENCODING](#firmware_encoding) | error | 文件编码无法解码为文本 | 转成 UTF-8 再跑 |

## 契约生成

| 代码 | 级别 | 含义 | 怎么处理 |
|---|---|---|---|
| [NO_CONTROLLER](#no_controller) | error | 快照里没识别出主控 MCU，无从生成契约 | 检查快照，或用 --controller 显式指定位号 |
| [CONTROLLER_NOT_FOUND](#controller_not_found) | error | --controller 指定的位号不在快照里 | 核对位号拼写 |
| [CONTROLLER_FORCED](#controller_forced) | info | 位号没被自动识别为主控，但被 --controller 强制纳入 | 确认这个位号确实是主控 |
| [COMPONENT_WITHOUT_DESIGNATOR](#component_without_designator) | warn | 器件没有位号，已从契约中排除 | 到 EDA 里补位号 |
| [DUPLICATE_COMPONENT_MERGED](#duplicate_component_merged) | warn | 同一 primitiveId 的分段记录按脚号合并 | 确认脚号没冲突 |
| [PIN_WITHOUT_NUMBER](#pin_without_number) | warn | 脚没有编号，已从契约中排除 | 到 EDA 里补脚号 |
| [RESERVED_PIN_USED](#reserved_pin_used) | warn | 保留脚被当普通信号用 | 到 EDA 里改接到可分配脚 |
| [MULTI_CONTROLLER_PIN_ON_NET](#multi_controller_pin_on_net) | error | 网络同时挂了多个不同主控的脚 | 拆线，或明确其中一个是输入或高阻 |
| [SAME_CONTROLLER_LOOPBACK](#same_controller_loopback) | warn | 同一主控的两个脚短接在同一网络 | 确认是有意回环还是接错 |
| [DUPLICATE_FIRMWARE_PIN](#duplicate_firmware_pin) | error | 同一个固件引脚号被两个网络占用 | 检查原理图上该脚的连线 |
| [DANGLING_SIGNAL](#dangling_signal) | warn | 网络只接主控脚，没接任何外围器件 | 补外围或确认是预留 |

## 固件校验

| 代码 | 级别 | 含义 | 怎么处理 |
|---|---|---|---|
| [FIRMWARE_PIN_DUPLICATE](#firmware_pin_duplicate) | error | 固件引脚号被指向不同网络的多个宏占用 | 给其中一个宏换脚 |
| [PIN_NUMBER_MISMATCH](#pin_number_mismatch) | error | 固件写的引脚号和原理图对不上 | 按 fix 建议的编号改，或 pincontract fix --apply |
| [PIN_NOT_IN_SCHEMATIC](#pin_not_in_schematic) | warn | 原理图上没有这个固件引脚号 | 确认这个宏是不是多余的 |
| [PIN_SPARE_STALE](#pin_spare_stale) | warn | 头文件把已接网络的脚当成空闲脚，头文件旧了 | 重新 gen 头文件 |
| [FIRMWARE_PIN_ON_RESERVED](#firmware_pin_on_reserved) | error | 固件脚接在原理图的保留脚上 | 改接到可分配脚 |
| [PIN_IS_MODULE_PAD](#pin_is_module_pad) | error | 把模块焊盘号当成 MCU IO 号写进固件 | 按 fix 建议写模块侧的脚名 |
| [NET_SHARED_BY_CONTROLLERS](#net_shared_by_controllers) | error | 网络同时挂多个主控脚，固件不能各自当输出驱动 | 拆线或明确输入或高阻 |
| [NET_NOT_IN_SCHEMATIC](#net_not_in_schematic) | error | 宏名指向的网络在原理图里不存在 | 核对网络名或补线 |
| [MACRO_MISSING_FOR_NET](#macro_missing_for_net) | error | 原理图的网络在固件里没有对应宏 | 补宏或 gen 后复制定义 |
| [SIGNAL_MISSING_IN_FIRMWARE](#signal_missing_in_firmware) | info | 原理图信号已接主控，固件里没对应宏 | 确认是否要补宏 |

## 图板对账

| 代码 | 级别 | 含义 | 怎么处理 |
|---|---|---|---|
| [PCB_CAPTURE_FAILED](#pcb_capture_failed) | error | PCB 实测网络抓取失败，第三层对账没跑 | 检查 capture --with-pcb 与 EDA 连接 |
| [PCB_NET_MISSING_IN_BOARD](#pcb_net_missing_in_board) | error | 原理图网络在 PCB 上不存在 | 改图后重新导入网表到板 |
| [PCB_PIN_SWAPPED](#pcb_pin_swapped) | error | 同一网络在原理图和 PCB 上的脚位不一致 | 核对两端焊盘编号体系 |
| [PCB_PAD_NUMBER_DIFFERS](#pcb_pad_number_differs) | info | 位号一致但焊盘号与原理图脚号不同 | 确认模块的编号映射 |
| [PCB_NET_MEMBER_MISMATCH](#pcb_net_member_mismatch) | error | 网络的连接成员图板不一致 | 逐脚核对并同步两端 |
| [PCB_NET_MISSING_IN_SCHEMATIC](#pcb_net_missing_in_schematic) | warn | PCB 上的网络在原理图里没有 | 检查板层孤立线或改板痕迹 |

## 一条特殊规则

契约阶段的问题进入 check 报告时会加 CONTRACT_ 前缀，比如 MULTI_CONTROLLER_PIN_ON_NET
报成 CONTRACT_MULTI_CONTROLLER_PIN_ON_NET。这类问题在契约生成阶段就判出来了，
与固件和 PCB 都无关。
