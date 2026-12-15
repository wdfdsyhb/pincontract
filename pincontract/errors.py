"""Error code encyclopedia for pincontract.

Single source of truth for check/gen diagnostics. CLI and docs share this table.
"""
from __future__ import annotations

import json

_TABLE_JSON = r'''[["FIRMWARE_PATH_MISSING","固件扫描","error","固件路径不存在，后续校验未执行","检查 --firmware 指的路径"],["FIRMWARE_NO_SOURCE","固件扫描","error","目录里没有可扫的源码（.h/.hh/.hpp/.c/.cc/.cpp/.inc/.ino/.cxx/.hxx）","指到真正的固件源码目录"],["FIRMWARE_NO_PINS","固件扫描","error","扫到了源码但认出 0 个引脚宏","检查宏名写法是否符合 pincontract gen 的命名，或换到正确目录"],["FIRMWARE_UNREADABLE","固件扫描","error","文件读不到（权限或路径问题）","检查文件权限"],["FIRMWARE_EMPTY","固件扫描","error","文件是空的","空文件先删掉或填内容"],["FIRMWARE_BINARY","固件扫描","error","文件含 NUL 字节，看起来是二进制","别把编译产物当源码传"],["FIRMWARE_ENCODING","固件扫描","error","文件编码无法解码为文本","转成 UTF-8 再跑"],["HEADER_NOT_FOUND","契约生成","error","快照里没有找到对外排针/连接器，排针契约无从生成","确认快照抓的是载板/扩展板这一页；排针封装名要带 HDR-/CONN-TH/PZ254 这类特征，或用 --port 显式指定位号"],["HEADER_NO_SIGNAL","契约生成","warn","排针上只有电源和地，一个信号网络都没有","确认这份快照是载板/扩展板的信号页；若确实是电源排针，可忽略"],["FAMILY_UNCOVERED","契约生成","warn","主控不在规则表任何家族里，引脚名到固件脚号全部落到未解析，不会猜","在规则表给这个家族补一条 familyRules（match.pinName + gpio），或忽略这条提示、手写脚号"],["POLARITY_CONFLICT","契约生成","warn","同一网络上的单向器件接法相反，拓扑既推得出高有效也推得出低有效，极性无法唯一确定","核对同一网络 LED/二极管的阳极阴极方向与限流电阻；改原理图消除矛盾后重抓快照"],["NO_CONTROLLER","契约生成","error","快照里没识别出主控 MCU，无从生成契约","检查快照，或用 --controller 显式指定位号"],["CONTROLLER_WITHOUT_PINS","契约生成","error","主控进了契约但名下 0 只脚，契约是空壳","检查该器件的脚号是否为空，或换 --controller 位号"],["CONTROLLER_NOT_FOUND","契约生成","error","--controller 指定的位号不在快照里","核对位号拼写"],["CONTROLLER_FORCED","契约生成","info","位号没被自动识别为主控，但被 --controller 强制纳入","确认这个位号确实是主控"],["COMP_METADATA_CHANGED","快照摄取","info","器件元数据（供应商编号/库型号）被补齐或改写，不算换料","无需处理；确认不是真换了器件即可"],["COMPONENT_WITHOUT_DESIGNATOR","契约生成","warn","器件没有位号，已从契约中排除","到 EDA 里补位号"],["DUPLICATE_COMPONENT_MERGED","契约生成","warn","同一 primitiveId 的分段记录按脚号合并","确认脚号没冲突"],["PIN_WITHOUT_NUMBER","契约生成","warn","脚没有编号，已从契约中排除","到 EDA 里补脚号"],["RESERVED_PIN_USED","契约生成","warn","保留脚被当普通信号用","到 EDA 里改接到可分配脚"],["MULTI_CONTROLLER_PIN_ON_NET","契约生成","error","网络同时挂了多个不同主控的脚","拆线，或明确其中一个是输入或高阻"],["SAME_CONTROLLER_LOOPBACK","契约生成","warn","同一主控的两个脚短接在同一网络","确认是有意回环还是接错"],["DUPLICATE_FIRMWARE_PIN","契约生成","error","同一个固件引脚号被两个网络占用","检查原理图上该脚的连线"],["DANGLING_SIGNAL","契约生成","warn","网络只接主控脚，没接任何外围器件","补外围或确认是预留"],["FIRMWARE_CONDITIONAL_DEFINE","固件校验","warn","宏定义落在 #if/#ifdef 分支里且分支求不出来，无法判定哪条生效","用 --define KEY=VAL 指定活动分支后重跑；或把分支定义挪到独立头文件"],["FIRMWARE_PIN_DUPLICATE","固件校验","error","固件引脚号被指向不同网络的多个宏占用","给其中一个宏换脚"],["PIN_NUMBER_MISMATCH","固件校验","error","固件写的引脚号和原理图对不上","按 fix 建议的编号改，或 pincontract fix --apply"],["FIRMWARE_PIN_UNRESOLVED","固件校验","warn","这只脚该由固件认领，但规则表没把脚名换算成固件引脚号，无法判断对错","在 pin-rules.json 的 familyRules 补一条覆盖该脚名的 match.pinName；补上之前不做自动修复"],["PIN_NOT_IN_SCHEMATIC","固件校验","warn","原理图上没有这个固件引脚号","确认这个宏是不是多余的"],["PIN_SPARE_STALE","固件校验","warn","头文件把已接网络的脚当成空闲脚，头文件旧了","重新 gen 头文件"],["FIRMWARE_PIN_ON_RESERVED","固件校验","error","固件脚接在原理图的保留脚上","改接到可分配脚"],["FIRMWARE_PIN_ON_SPARE","固件校验","warn","宏对不上任何网络且指向空闲脚，老版本这里完全静默","确认是有意借用空闲脚（注释说明），否则换宏名或换脚"],["PIN_IS_MODULE_PAD","固件校验","error","把模块焊盘号当成 MCU IO 号写进固件","按 fix 建议写模块侧的脚名"],["NET_SHARED_BY_CONTROLLERS","固件校验","error","网络同时挂多个主控脚，固件不能各自当输出驱动","拆线或明确输入或高阻"],["NET_NOT_IN_SCHEMATIC","固件校验","error","宏名指向的网络在原理图里不存在","核对网络名或补线"],["MACRO_MISSING_FOR_NET","固件校验","error","原理图的网络在固件里没有对应宏","补宏或 gen 后复制定义"],["SIGNAL_MISSING_IN_FIRMWARE","固件校验","info","原理图信号已接主控，固件里没对应宏","确认是否要补宏"],["PCB_CAPTURE_FAILED","图板对账","error","PCB 实测网络抓取失败，第三层对账没跑","检查 capture --with-pcb 与 EDA 连接"],["PCB_NET_MISSING_IN_BOARD","图板对账","error","原理图网络在 PCB 上不存在","改图后重新导入网表到板"],["PCB_PIN_SWAPPED","图板对账","error","同一网络在原理图和 PCB 上的脚位不一致","核对两端焊盘编号体系"],["PCB_PAD_NUMBER_DIFFERS","图板对账","info","位号一致但焊盘号与原理图脚号不同","确认模块的编号映射"],["PCB_NET_MEMBER_MISMATCH","图板对账","error","网络的连接成员图板不一致","逐脚核对并同步两端"],["PCB_EXTRA_MECHANICAL_PAD","图板对账","info","板上网络多出的机械焊盘（安装孔/无网络脚），不算连接差异","无需处理；确认真连接则回原理图补画后重导网表"],["PCB_EXTRA_TEST_PAD","图板对账","info","板上网络多出的测试点/基准点焊盘（TP/FT/FID），不算连接差异","无需处理；确认真连接则回原理图补画后重导网表"],["PCB_NET_MISSING_IN_SCHEMATIC","图板对账","warn","PCB 上的网络在原理图里没有","检查板层孤立线或改板痕迹"],["SNAPSHOT_UNREADABLE","快照摄取","error","读不到快照文件（路径错或权限问题）","检查 --snapshot 路径与文件权限"],["SNAPSHOT_NOT_JSON","快照摄取","error","快照文件不是合法 JSON","用 easyeda sch read 重新生成，别手写一半"],["SNAPSHOT_SHAPE","快照摄取","error","快照顶层不是对象","确认导出的是 sch read 的完整 JSON"],["NETLIST_FLAG_INVALID","快照摄取","error","netlistAvailable 不是布尔也不是 true/false 字符串","用 easyeda 1.25.2 的 sch read 重取"],["NETLIST_MUTED","快照摄取","error","网表不可用（netlistAvailable=false），所有脚 net 都是 null","先看 netlistError 原因，修 EDA 连接后重取快照"],["NETLIST_FLAG_MISSING","快照摄取","error","快照缺 netlistAvailable 字段，无法证明网表可信","用 easyeda 1.25.2 的 sch read 重取"],["DUPLICATE_DESIGNATOR","快照摄取","error","同一位号出现在多个 primitiveId 上，身份不明","到 EDA 里改掉重复位号再重新抓"],["DUPLICATE_DESIGNATOR_NO_ID","快照摄取","error","同一位号重复出现且两条记录都没有 primitiveId，无法证明是分段导出","确认原理图没有重号，或用新版 easyeda 重抓快照"],["NET_MEMBER_GHOST","快照摄取","warn","网络里的成员脚不在任何器件上，已从契约剔除","检查网表是否过期，重新 sch read 取快照"],["NO_COMPONENTS","快照摄取","error","快照里没有任何器件，通常是空页或页没加载","确认原理图页已加载且非空"],["NET_PIN_DESYNC","快照摄取","error","快照自相矛盾：器件脚上的网络与 nets[] 成员表对不上（同一份数据里两种说法）","两份数据谁对不知道，不能挑一份继续算；用 easyeda sch read 重抓快照，仍矛盾就说明导出侧有 bug"],["HEADER_PORT_NOT_RECOGNIZED","契约生成","warn","--port 显式指定的位号，封装/位号不像排针（自定义连接器、非标封装），按你指定的当排针处理","确认这个连接器确实是对外接口；不想它进契约就不用 --port 指定"],["DUPLICATE_MACRO_ACROSS_FILES","固件校验","warn","同一个引脚宏在多个文件里各定义了一次，哪个生效取决于 include 顺序","确认只有一个真值：把其余的删掉或改名；多板工程请把各自的引脚宏放到不同前缀下"],["COMP_ADDED","改版对比","info","改版后新增了这个位号的器件","确认新器件是否需要固件改动（驱动、初始化、供电时序）"],["COMP_REMOVED","改版对比","info","改版后这个位号的器件没了","把固件里对它的引用删掉，避免编过但运行时空指针"],["COMP_REPLACED","改版对比","warn","位号没变但器件换了身份（封装、器件类型或真名换真名），固件按旧器件写的驱动参数作废","核对新器件的引脚定义与驱动参数；光比网络名会得出「完全一致」，不报这条就会漏"],["PIN_ADDED","改版对比","info","改版后这只脚是新出现的","确认固件里是否有对应初始化"],["PIN_REMOVED","改版对比","warn","改版后这只脚没了（原来接某个网络，或原来悬空）","把固件里对它的引用删掉"],["PIN_NET_CHANGED","改版对比","warn","这只脚接的网络变了（换网络、新接、或变成悬空）","按新网络改固件引脚宏；impact 会把受影响的宏列出来"],["UNATTRIBUTED","改版对比","info","这条冲突找不到对应的改版条目（可能是固件侧自己改的，或改版只动了 PCB）","对照冲突原文人工确认；不是工具漏算，是这次改版确实没解释它"],["ERC_LED_NO_RESISTOR","电气规则","warn","LED 两端网络都没接限流电阻","在 LED 与其中一端网络之间串一只限流电阻（如 1k）"],["ERC_I2C_NO_PULLUP","电气规则","warn","I2C 的 SDA/SCL 网络上找不到到正电源轨的上拉电阻","给该网络加一只 4.7k 上拉到 3V3（或主控 IO 电平对应的电源轨）"],["ERC_KEY_NO_PULL","电气规则","warn","按键网络既没有上拉也没有下拉电阻，悬空时电平不确定","给该网络加一只 10k 上拉到 3V3，或启用主控内部上拉并在固件里写明"],["ERC_RAIL_VOLTAGE_MISMATCH","电气规则","error","器件电源脚标称电压与所接电源轨不一致","核对器件的供电范围；3.3V 器件接到 5V 轨需要降压或换 3.3V 轨"]]'''
_TABLE = [tuple(x) for x in json.loads(_TABLE_JSON)]

PHASES = ["快照摄取", "固件扫描", "契约生成", "固件校验", "图板对账", "改版对比", "电气规则"]
DOC_URL = "https://github.com/wdfdsyhb/pincontract/blob/main/docs/ERRORS.md"


def all_codes():
    return [
        {"code": c, "phase": p, "severity": s, "summary": m, "fix": f}
        for c, p, s, m, f in _TABLE
    ]


def find(code):
    key = code.strip().upper()
    for item in all_codes():
        if item["code"] == key:
            return item
    return None


def anchor(code):
    return DOC_URL + "#" + code.strip().lower()


def render_one(item):
    tick = chr(96)
    return "\n".join([
        "# " + item["code"],
        "",
        "- 阶段：" + item["phase"],
        "- 级别：" + item["severity"],
        "- 含义：" + item["summary"],
        "",
        "**怎么处理**：" + item["fix"],
        "",
        "完整码表见 " + tick + "python -m pincontract errors" + tick + " 或 docs/ERRORS.md。",
        "",
    ])


def render_markdown():
    tick = chr(96)
    lines = [
        "# pincontract 错误码百科",
        "",
        "check/gen/摄取阶段输出的每个方括号代码都在这里，改版对比（diff/impact）的输出码也收在后面。级别 error 是诊断严重度：",
        "契约与固件阶段的 error 让退出码变成 2；快照摄取的 error 属输入/环境问题，退出码为 1。",
        "warn 和 info 不阻断。",
        "",
        "一条命令查全部：" + tick + "python -m pincontract errors" + tick + "；查单个："
        + tick + "python -m pincontract errors --code PIN_NUMBER_MISMATCH" + tick + "。",
        "",
    ]
    for phase in PHASES:
        items = [x for x in all_codes() if x["phase"] == phase]
        if not items:
            continue
        lines += ["## " + phase, "", "| 代码 | 级别 | 含义 | 怎么处理 |", "|---|---|---|---|"]
        for x in items:
            lines.append("| <a id=\"" + x["code"].lower() + "\"></a>["
                         + x["code"] + "](#" + x["code"].lower() + ") | "
                         + x["severity"] + " | " + x["summary"] + " | " + x["fix"] + " |")
        lines.append("")
    lines += [
        "## 一条特殊规则",
        "",
        "契约阶段的问题进入 check 报告时会加 CONTRACT_ 前缀，比如 MULTI_CONTROLLER_PIN_ON_NET",
        "报成 CONTRACT_MULTI_CONTROLLER_PIN_ON_NET。这类问题在契约生成阶段就判出来了，",
        "与固件和 PCB 都无关。",
        "",
    ]
    return "\n".join(lines)
