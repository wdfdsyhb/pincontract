"""把 `easyeda sch read` 的 JSON 变成 Snapshot，并做可用性守卫。

守卫原则（对应 SKILL.md 硬边界）：
- netlistAvailable=false 时每个脚都是 null、floatingPins 是全集，
  那是"网表静音"，不是设计结论，必须拒绝而不是当成"全部悬空"。
- 缺 pin 数字/位号的器件不能进契约，记为 skipped 并明说原因，不猜。
- 同一页出现重复位号视为身份不明，拒绝（多单元器件另行按 subParts 合并）。
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .model import Component, IngestError, Net, Pin, Snapshot


_FLAG_BAD = object()

# sch read 里天然没有位号的元素：图框、电源/网络标记、总线、纯图形。
# 它们出现在 components[] 里只是为了给几何信息，不该按「器件缺位号」告警。
_NON_PART_TYPES = frozenset({"sheet", "netflag", "netport", "bus", "graphic", "text"})


def _as_flag(v: Any) -> bool | None | object:
    """netlistAvailable 归一成 True/False/None。

    真机与手写快照里这个字段既可能是 true，也可能是字符串 "false"。
    以前只判 `is False`，字符串 "false" 直接漏过守卫 → 生成一份空契约还 exit 0
    （评审实测到的那条）。认不出的值返回哨兵，由调用方报 NETLIST_FLAG_INVALID。
    """
    if isinstance(v, bool):
        return v
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("true", "1", "yes"):
            return True
        if s in ("false", "0", "no"):
            return False
        return _FLAG_BAD
    if isinstance(v, int) and v in (0, 1):
        return bool(v)
    return _FLAG_BAD


def _as_int(v: Any, default: int) -> int:
    """degree 这类计数：拿到 "abc" 不能抛栈，退回默认值。"""
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _as_float(v: Any) -> float | None:
    if isinstance(v, (int, float)):
        return float(v)
    return None


def _as_text(v: Any) -> str:
    """把 footprint 这类字段统一成字符串。

    真机 fact：sch read 的 footprint 既可能是字符串，也可能是一整个对象
    {"libraryUuid":…,"name":"WIRELM-SMD_ESP32-S3-WROOM-1","uuid":…}。
    直接 str(dict) 会把 Python repr 塞进头文件注释和识别日志里，
    取 name 才是人看的那一层。
    """
    if v is None:
        return ""
    if isinstance(v, dict):
        return str(v.get("name") or v.get("title") or "").strip()
    return str(v).strip()


def load_snapshot(path: str | Path, *, project: str | None = None, page: str | None = None) -> Snapshot:
    raw_path = Path(path)
    try:
        text = raw_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise IngestError("SNAPSHOT_UNREADABLE", f"读不到快照 {raw_path}: {exc}") from exc
    try:
        doc = json.loads(text)
    except json.JSONDecodeError as exc:
        raise IngestError("SNAPSHOT_NOT_JSON", f"{raw_path} 不是合法 JSON: {exc}") from exc
    return parse_snapshot(doc, project=project, page=page, source=str(raw_path))


def parse_snapshot(
    doc: dict[str, Any],
    *,
    project: str | None = None,
    page: str | None = None,
    source: str = "<inline>",
) -> Snapshot:
    if not isinstance(doc, dict):
        raise IngestError("SNAPSHOT_SHAPE", "快照顶层必须是对象")

    # sch read 把结果放在 result 下；也接受直接给 result 的裁剪文件。
    body = doc.get("result") if isinstance(doc.get("result"), dict) else doc

    netlist_available = _as_flag(body.get("netlistAvailable"))
    if netlist_available is _FLAG_BAD:
        raise IngestError(
            "NETLIST_FLAG_INVALID",
            "netlistAvailable 字段既不是布尔也不是 \"true\"/\"false\" 字符串（拿到的是 {!r}）；"
            "无法证明网表可信，请用 easyeda 1.25.2 的 sch read 重取".format(body.get("netlistAvailable")),
        )
    if netlist_available is False:
        err = body.get("netlistError") or "未给出原因"
        raise IngestError(
            "NETLIST_MUTED",
            "网表不可用（netlistAvailable=false）：此时所有脚 net 都是 null、"
            f"floatingPins 是全集，不能当成设计结论。原因：{err}",
        )
    if netlist_available is None:
        raise IngestError(
            "NETLIST_FLAG_MISSING",
            "快照缺 netlistAvailable 字段，无法证明网表可信；请用 easyeda 1.25.2 的 sch read 重取",
        )

    components: list[Component] = []
    components_by_desig: dict[str, Component] = {}
    dropped: list[dict] = []
    seen: dict[str, str] = {}
    for item in body.get("components") or []:
        if not isinstance(item, dict):
            continue
        designator = str(item.get("designator") or "").strip()
        if not designator:
            # 真机 sch read 会把图框（sheet）和电源/网络标记（netflag）也列进
            # components：它们天生没有位号，报「回原理图编个位号」是噪音，
            # 真机快照里一次就冒出 6 条。只对真正的器件（part 或类型未知）
            # 保留这条警告——那才可能是主控或唯一外设。
            ctype = str(item.get("componentType") or "").strip().lower()
            if ctype in _NON_PART_TYPES:
                continue
            # 没位号的器件不能悄悄扔掉：它可能是主控，也可能是唯一的外设。
            dropped.append({
                "kind": "component",
                "reason": "器件没有位号（designator 为空），无法定位也无法进契约",
                "name": str(item.get("name") or ""),
                "primitiveId": str(item.get("primitiveId") or ""),
            })
            continue
        primitive_id = str(item.get("primitiveId") or "")
        # 先解析脚，不管这份记录是不是重复：同一位号同一 primitiveId 可能是
        # 分段导出的（U1 的 1-4 脚一份、5/8/9 脚一份），整条丢掉第二份会让
        # BUTTON/I2C 这些信号从契约里凭空消失，而且 dropped 里根本看不到。
        pins: list[Pin] = []
        for p in item.get("pins") or []:
            if not isinstance(p, dict):
                continue
            number = str(p.get("number") or "").strip()
            if not number:
                dropped.append({
                    "kind": "pin",
                    "designator": designator,
                    "reason": "脚没有编号（number 为空），无法与 PCB 焊盘对位",
                    "name": str(p.get("name") or ""),
                    "net": str(p.get("net") or ""),
                })
                continue
            net = p.get("net")
            pins.append(
                Pin(
                    number=number,
                    name=str(p.get("name") or "").strip(),
                    net=(str(net).strip() if net not in (None, "") else None),
                )
            )
        if designator in seen:
            # primitiveId 是"这是同一个物理器件"的唯一凭据。两边都为空时
            # 空 == 空 会静默走合并分支，把两个真实不同的器件（或一份坏导出）
            # 当成"分段导出"合并，脚被悄悄并到一起。没有身份就不能合并。
            if not seen[designator] and not primitive_id:
                raise IngestError(
                    "DUPLICATE_DESIGNATOR_NO_ID",
                    f"位号 {designator} 重复出现，但两条记录都没有 primitiveId，"
                    "无法证明是同一个器件的分段导出。先确认原理图上没有重号，或用新版 easyeda 重抓快照",
                )
            if seen[designator] == primitive_id:
                # 同一 primitiveId 的分段记录：按脚号并进已有器件，不整条丢。
                existing = components_by_desig[designator]
                have = {p.number for p in existing.pins}
                merged: list[str] = []
                conflicts: list[str] = []
                for pin in pins:
                    if pin.number not in have:
                        existing.pins.append(pin)
                        have.add(pin.number)
                        merged.append(pin.number)
                    else:
                        old = existing.pin(pin.number)
                        if old is not None and (old.name, old.net) != (pin.name, pin.net):
                            conflicts.append(pin.number)
                if merged or conflicts:
                    existing.pins.sort(key=_pin_sort_key)
                    dropped.append({
                        "kind": "duplicate_merged",
                        "reason": "同一位号与同一 primitiveId 的分段记录：合并脚 {}，脚号冲突 {}".format(
                            ",".join(merged) or "无", ",".join(conflicts) or "无"),
                        "designator": designator,
                        "primitiveId": primitive_id,
                        "mergedPins": merged,
                        "conflictPins": conflicts,
                    })
                else:
                    dropped.append({
                        "kind": "duplicate",
                        "reason": "同一位号与同一 primitiveId 完全重复，按冗余副本丢弃",
                        "designator": designator,
                        "primitiveId": primitive_id,
                    })
                continue
            raise IngestError(
                "DUPLICATE_DESIGNATOR",
                f"位号 {designator} 出现在多个 primitiveId 上（{seen[designator]} / {primitive_id}），"
                "身份不明，先修位号再生成契约",
            )
        seen[designator] = primitive_id
        pins.sort(key=_pin_sort_key)
        comp = Component(
            designator=designator,
            primitive_id=primitive_id,
            component_type=str(item.get("componentType") or ""),
            name=str(item.get("name") or ""),
            unique_id=str(item.get("uniqueId") or ""),
            footprint=_as_text(item.get("footprint")),
            supplier_id=str(item.get("supplierId") or ""),
            x=_as_float(item.get("x")),
            y=_as_float(item.get("y")),
            pins=pins,
        )
        components.append(comp)
        components_by_desig[designator] = comp
    if not components:
        raise IngestError("NO_COMPONENTS", "快照里没有任何器件；确认原理图页已加载且不是空页")

    components.sort(key=lambda c: _designator_sort_key(c.designator))

    # 权威网表里的成员必须真在该器件的脚上。不校验的话，幽灵成员
    # （U1.9，而 U1 只有 1 号脚）在 signals 里消失、在 pcbcheck 里却参与对账，
    # 图侧和板侧用的不是同一份成员表，会出现"契约没这条信号、PCB 却说缺/多"。
    known_pins: set[str] = set()
    for c in components:
        for p in c.pins:
            known_pins.add(c.designator + "." + p.number)

    nets: list[Net] = []
    for n in body.get("nets") or []:
        if not isinstance(n, dict):
            continue
        name = str(n.get("net") or "").strip()
        if not name:
            continue
        keys = tuple(str(k) for k in (n.get("pins") or []))
        ghosts = [k for k in keys if k not in known_pins]
        if ghosts:
            dropped.append({
                "kind": "net_member",
                "reason": "网络 {} 的成员不在任何器件脚上，已剔除".format(name),
                "net": name,
                "pins": ghosts,
            })
            keys = tuple(k for k in keys if k in known_pins)
            if not keys:
                # 成员全是幽灵：这条网在器件上根本不存在，留着会变成
                # 「契约里没这只脚、PCB 却说缺/多」的矛盾数据。
                dropped.append({
                    "kind": "net_dropped",
                    "reason": "网络 {} 的成员全不在任何器件脚上，整条剔除".format(name),
                    "net": name,
                })
                continue
        nets.append(
            Net(
                net=name,
                pins=keys,
                degree=_as_int(n.get("degree"), len(keys)),
                is_global=bool(n.get("isGlobal")),
            )
        )
    nets.sort(key=lambda n: n.net)

    # 双向一致性：器件脚上的 net 与 nets[] 的成员表必须是同一件事。
    # 官方网表偶尔会出现 U1.4.net="LED" 而 nets["LED"].pins=[] 这种自相矛盾，
    # 继续往下走的话，契约按"脚上有网"生成、PCB 对账按"网里没有成员"判断，
    # 最后只冒一条 DANGLING_SIGNAL 警告，两边各说各话。这种事没有"更可信的一份"，
    # 只能当输入错误退回去重抓。
    member_of: dict[str, str] = {}
    for n in nets:
        for k in n.pins:
            member_of.setdefault(k, n.net)
    net_names = {n.net for n in nets}
    desync: list[str] = []
    for c in components:
        for pin in c.pins:
            key = c.designator + "." + pin.number
            listed = member_of.get(key)
            if pin.net and pin.net not in net_names:
                # 整条网不在 nets[] 里：多半是快照被裁剪过（只导出了部分网络），
                # 没有可比对的对象，不是矛盾。记下来但不拦。
                dropped.append({
                    "kind": "net_missing_from_table",
                    "reason": "{} 脚上的网络 {} 不在 nets[] 里（快照可能只导了部分网络）".format(key, pin.net),
                    "net": pin.net,
                    "pins": [key],
                })
            elif pin.net and listed is None:
                desync.append("{} 脚上是 {}，但 nets[] 里这条网的成员项没有它".format(key, pin.net))
            elif pin.net and listed != pin.net:
                desync.append("{} 脚上是 {}，nets[] 却把它记在 {} 名下".format(key, pin.net, listed))
            elif not pin.net and listed is not None:
                # 反向（脚悬空但网里列了它）不拦：契约按脚算，这脚就是没有信号，
                # 结论不会被带偏，最多是 PCB 对账时多一条无人认领的成员。
                # 记下来让人能看见，但不该因为一条冗余成员整份快照作废。
                dropped.append({
                    "kind": "net_member_unbacked",
                    "reason": "网络 {} 在 nets[] 里列了 {}，但那脚上没有网络".format(listed, key),
                    "net": listed,
                    "pins": [key],
                })
    if desync:
        shown = desync[:8]
        more = "" if len(desync) <= 8 else "（另有 {} 处）".format(len(desync) - 8)
        raise IngestError(
            "NET_PIN_DESYNC",
            "快照自相矛盾：器件脚上的网络与 nets[] 成员表对不上——{} {}{}；"
            "两份数据谁对不知道，不能挑一份继续算，请用 easyeda sch read 重抓".format(
                "；".join(shown), more, ""
            ),
        )

    floating = [str(x) for x in (body.get("floatingPins") or [])]

    # 可选的 PCB 实测网络块（capture --with-pcb 写入）：三层校验的数据源。
    # 没有这块就跳过 PCB 对账——两层校验（图↔固件）照常跑。
    pcb_available = False
    pcb_nets: list[Net] = []
    pcb_body = body.get("pcb")
    # 区分"没启用 PCB 对账"（pcb 块整个不存在）和"带了 --with-pcb 但抓取失败"
    # （pcb 块存在、available=false、带 note）。后者必须浮出来，否则 CI 分不清
    # 用户压根没抓和抓了没抓到，会把失败当成功放行。
    # 畸形 pcb 块（"pcb": "oops" / [] / 数字）必须当"抓了没抓到"报出来：
    # 旧写法 isinstance 为假 → pcb_capture_failed=False，整块静默跳过，
    # CI 把一份坏快照当"没启用第三层校验"放行。
    pcb_malformed = pcb_body is not None and not isinstance(pcb_body, dict)
    pcb_flag = _as_flag(pcb_body.get("available")) if isinstance(pcb_body, dict) else None
    # 字符串 "false"/"0"/"no" 必须和布尔 False 一样按抓失败处理；否则真值判定
    # 会把它当 available=true，后面 nets 是空的，冒出一堆 PCB_NET_MISSING_IN_BOARD。
    # available 为 null 或垃圾值也算抓失败：pcb 块在手却拿不到可用标志，
    # 和布尔 false 一样是「抓了没抓到」，不能静默跳过让 CI 放行。
    pcb_capture_failed = pcb_malformed or (isinstance(pcb_body, dict) and pcb_flag is not True)
    if pcb_malformed:
        pcb_failure_note = "pcb 块不是对象（{}），无法判读抓取结果".format(type(pcb_body).__name__)
    else:
        pcb_failure_note = str(pcb_body.get("note") or "") if pcb_capture_failed else ""
    if pcb_flag is True:
        pcb_available = True
        for n in pcb_body.get("nets") or []:
            if not isinstance(n, dict):
                continue
            name = str(n.get("net") or "").strip()
            if not name:
                continue
            keys = tuple(str(k) for k in (n.get("pins") or []))
            pcb_nets.append(
                Net(net=name, pins=keys, degree=_as_int(n.get("degree"), len(keys)), is_global=False)
            )
        pcb_nets.sort(key=lambda n: n.net)

    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()

    # 工程名与文档 uuid 在响应外壳的 context 里；没有 --page 时用它标页，
    # 不要写成 "all"（那不是合法页名，会让重新生成的命令行跑不通）。
    ctx = doc.get("context") if isinstance(doc.get("context"), dict) else {}
    # 多页合并快照要能自证「数据来自几张图」。capture 新版会写 page/pages，
    # 早先抓的快照只有 mergedPages，这里兜一层，老快照也不用重抓。
    merged_pages = body.get("mergedPages")
    page_list = body.get("pages") if isinstance(body.get("pages"), list) else []
    if not page and not str(body.get("page") or "").strip() and page_list:
        page_label = f"{len(page_list)} 页合并：" + " + ".join(str(p) for p in page_list)
    elif not page and not str(body.get("page") or "").strip() and isinstance(merged_pages, int) and merged_pages > 1:
        page_label = f"{merged_pages} 页合并"
    else:
        page_label = (
            page
            or str(body.get("page") or "").strip()
            or str(ctx.get("documentUuid") or "").strip()
            or "整张原理图"
        )
    project_label = (
        project
        or str(body.get("project") or "").strip()
        or str(ctx.get("projectName") or "").strip()
        or "unnamed"
    )

    return Snapshot(
        project=project_label,
        page=page_label,
        captured_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        netlist_available=True,
        components=components,
        nets=nets,
        floating_pins=sorted(floating),
        pcb_available=pcb_available,
        pcb_nets=pcb_nets,
        raw={
            "source": source,
            "sha256": digest,
            "body": body,
            "pcbCaptureFailed": pcb_capture_failed,
            "pcbFailureNote": pcb_failure_note,
        },
        dropped=dropped,
    )


def _pin_sort_key(p: Pin) -> tuple[int, int | str]:
    try:
        return (0, int(p.number))
    except ValueError:
        return (1, p.number)


def _designator_sort_key(designator: str) -> tuple[str, int, str]:
    prefix = ""
    digits = ""
    rest = ""
    for i, ch in enumerate(designator):
        if ch.isalpha() and not digits:
            prefix += ch
        elif ch.isdigit() and not rest:
            digits += ch
        else:
            rest = designator[i:]
            break
    try:
        num = int(digits) if digits else 0
    except ValueError:
        num = 0
    return (prefix, num, rest)