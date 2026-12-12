"""自包含 HTML 看板：一页看清这颗主控的脚都接到哪儿去了。

为什么要有它：Markdown 表在评审会上没法看。评审要的是"扫一眼就明白
现在什么状态"——哪些脚接了东西、哪些空着、哪些脚名和网络对不上。
表格三十行往下就没人读了。

自包含的意思是一个 .html 文件双击就能开：不引 CDN、不拉字体、不发请求。
评审环境可能没网，演讲机器可能连不上内网，都不能让看板变成白屏。
所以 CSS 和筛选脚本全内联，图形全用 div + flex，没有 canvas、没有 SVG 依赖。

v2 的四件事，同样只为「扫一眼就明白」服务：
- 深色样式跟随系统（prefers-color-scheme），夜间评审会不刺眼；
- 打印样式保证纸上也能读（筛选框隐藏、卡片不跨页断开）；
- 表头吸顶 + 窄屏横向滚动，宽表在手机上不再挤成一团；
- 内联筛选：一个输入框按脚名/网络/宏过滤卡片与表格行，原生 JS。
"""

from __future__ import annotations

import re
from html import escape
from typing import Any

from .lint import conflict_source

# 角色配色。不用红绿区分对错，而按"这只脚在电路里干什么"上色：
# 电源/地/复位这些固定功能的脚不参与分配，看的颜色应该跟可分配脚分开；
# 悬空和未解析用虚线边框标出来，因为它们才是需要人看一眼的。
_ROLE_STYLE: dict[str, tuple[str, str]] = {
    # role 的实际取值来自 roles.classify_pin：gpio / power / ground / reserved /
    # spare（补上来之前 gpio 全落到 unknown 灰，整版看着像没上色）。
    "gpio": ("#12457a", "#e7f0f9"),
    "power": ("#8b1f1f", "#fdeaea"),
    "ground": ("#2b2b2b", "#eeeeee"),
    "reserved": ("#8a5a00", "#fff4dc"),
    "spare": ("#14532d", "#e9f7ee"),
    "unknown": ("#6b6b6b", "#f6f6f6"),
}

_ROLE_LABEL = {
    "gpio": "通用 IO",
    "power": "电源",
    "ground": "地",
    "reserved": "保留功能脚",
    "spare": "空闲",
    "unknown": "未判定",
}

_CSS = """
:root{--bg:#fbfbfa;--ink:#141414;--mute:#6b6b6b;--line:#e2e2df;--card:#fff;--code-bg:#f2f2ef}
@media (prefers-color-scheme:dark){
  :root{--bg:#15171a;--ink:#e8e8e6;--mute:#9a9a96;--line:#2c2f33;--card:#1d2024;--code-bg:#26292e}
}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;background:var(--bg);color:var(--ink);
  font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans SC",sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:40px 28px 80px}
@media (max-width:640px){.wrap{padding:24px 14px 60px}}
h1{font-size:26px;margin:0 0 6px;letter-spacing:-.01em}
h2{font-size:17px;margin:40px 0 14px;padding-bottom:8px;border-bottom:1px solid var(--line)}
.sub{color:var(--mute);font-size:13px;margin:0}
.filter{margin:18px 0 4px}
.filter input{width:100%;max-width:420px;padding:8px 12px;font:14px/1.4 inherit;
  color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:8px;outline:none}
.filter input:focus{border-color:var(--mute)}
.alert{margin:10px 0;padding:10px 12px;border-left:3px solid #b3261e;background:#fdecea;color:#7a1c16;font-size:13px}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(132px,1fr));gap:10px;margin:24px 0}
.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.stat b{display:block;font-size:24px;line-height:1.2;font-variant-numeric:tabular-nums}
.stat span{font-size:12px;color:var(--mute)}
.stat.bad b{color:#8b1f1f}.stat.warn b{color:#8a5a00}.stat.ok b{color:#14532d}
.stat.muted b{color:var(--mute);font-size:17px}
@media (prefers-color-scheme:dark){
  .stat.bad b{color:#e0938f}.stat.warn b{color:#d4b06a}.stat.ok b{color:#8fc9a8}.stat.muted b{color:var(--mute)}
}
.note{margin:10px 0;padding:10px 12px;border-left:3px solid #b9b9b4;background:#f4f4f1;color:#4a4a46;font-size:13px}
@media (prefers-color-scheme:dark){.note{background:#232629;border-left-color:#55584f;color:#b6b6b1}}
@media (prefers-color-scheme:dark){.alert{background:#3a2224;border-left-color:#c4524c;color:#e8b0ac}}
.tbl-box{overflow-x:auto}
table{width:100%;min-width:520px;border-collapse:collapse;font-size:13.5px;background:var(--card)}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-weight:600;font-size:12px;color:var(--mute);text-transform:uppercase;letter-spacing:.04em;
  position:sticky;top:0;background:var(--card);z-index:2;box-shadow:0 1px 0 var(--line)}
@media (min-width:900px){.tbl-box{overflow:visible}}
tr:last-child td{border-bottom:0}
tr[hidden]{display:none}
code{font:12.5px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;
  background:var(--code-bg);padding:1px 5px;border-radius:4px}
.pins{display:grid;grid-template-columns:repeat(auto-fill,minmax(126px,1fr));gap:8px}
.pin{border:1px solid var(--pfg,var(--line));border-radius:8px;padding:8px 10px;
  background:var(--pbg,var(--card));font-size:12px;position:relative;
  border-style:solid;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.pin.dashed{border-style:dashed}
/* 角色配色成对给浅色/深色两套，媒体查询切到深色时变量整体覆盖。
   红绿只用来区分「这只脚在电路里干什么」，不表示对错。 */
.pin-role-gpio{--pfg:#12457a;--pbg:#e7f0f9}
.pin-role-power{--pfg:#8b1f1f;--pbg:#fdeaea}
.pin-role-ground{--pfg:#2b2b2b;--pbg:#eeeeee}
.pin-role-reserved{--pfg:#8a5a00;--pbg:#fff4dc}
.pin-role-spare{--pfg:#14532d;--pbg:#e9f7ee}
.pin-role-unknown{--pfg:#6b6b6b;--pbg:#f6f6f6}
@media (prefers-color-scheme:dark){
  .pin-role-gpio{--pfg:#7fb0e0;--pbg:#1b2a3c}
  .pin-role-power{--pfg:#e0938f;--pbg:#3a2224}
  .pin-role-ground{--pfg:#a8a8a4;--pbg:#24272b}
  .pin-role-reserved{--pfg:#d4b06a;--pbg:#332b1c}
  .pin-role-spare{--pfg:#8fc9a8;--pbg:#1e3328}
  .pin-role-unknown{--pfg:#8a8a86;--pbg:#232629}
}
.pin .n{font:600 11px/1 ui-monospace,monospace;color:var(--mute)}
.pin .pn{font:600 13px/1.35 ui-monospace,monospace;margin-top:3px;word-break:break-all}
.pin .net{color:var(--mute);margin-top:3px;word-break:break-all}
.pin .net.empty{font-style:italic}
.legend{display:flex;flex-wrap:wrap;gap:14px;margin:10px 0 18px;font-size:12px;color:var(--mute)}
.legend i{display:inline-block;width:12px;height:12px;border-radius:3px;margin-right:6px;
  vertical-align:-1px;background:var(--pfg,var(--line));border:1px solid rgba(0,0,0,.15);
  -webkit-print-color-adjust:exact;print-color-adjust:exact}
.tag{display:inline-block;font-size:11px;padding:1px 6px;border-radius:999px;
  border:1px solid currentColor;margin-left:6px;vertical-align:1px}
.sev-error{color:#8b1f1f;font-weight:600}.sev-warn{color:#8a5a00;font-weight:600}.sev-info{color:#12457a}
.empty-note,.mute{color:var(--mute)}code.ok{color:#14532d;font-weight:600}
@media (prefers-color-scheme:dark){
  .sev-error{color:#e0938f}.sev-warn{color:#d4b06a}.sev-info{color:#7fb0e0}
  .empty-note{color:var(--mute)}
}
details{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px;margin:8px 0}
summary{cursor:pointer;font-weight:600;font-size:13.5px}
.empty-note{color:var(--mute);font-size:13px}
footer{margin-top:48px;padding-top:14px;border-top:1px solid var(--line);overflow-wrap:anywhere;
  color:var(--mute);font-size:12px}
@media print{
  body{background:#fff;color:#000}
  .wrap{max-width:none;padding:0 8px}
  .filter{display:none}
  th{position:static;box-shadow:none}
  .tbl-box{overflow:visible}
  .pin,.stat,details,tr{break-inside:avoid}
  h2{break-after:avoid}
}
"""


def _role_style(role: str) -> tuple[str, str]:
    return _ROLE_STYLE.get(role, _ROLE_STYLE["unknown"])


def _pin_card(pin: dict[str, Any]) -> str:
    role = pin.get("role") or "unknown"
    net = pin.get("net")
    classes = ["pin", "pin-role-" + str(role)]
    # 悬空、未解析的脚打虚线：这两类才是要人看一眼的，实线太容易被跳过
    if not net:
        classes.append("dashed")
    net_html = (
        f'<div class="net">{escape(net)}</div>'
        if net
        else '<div class="net empty">悬空</div>'
    )
    badge = ""
    if pin.get("spare"):
        badge = '<span class="tag">空闲</span>'
    elif pin.get("assignable"):
        badge = '<span class="tag">可分配</span>'
    # data-k 是筛选框的可搜文本：脚号 / 脚名 / 网络，全部小写。
    key = " ".join(str(pin.get(k) or "") for k in ("number", "name", "net")).lower()
    return (
        f'<div class="{" ".join(classes)}" data-k="{escape(key)}">'
        f'<div class="n">#{escape(str(pin.get("number")))}</div>'
        f'<div class="pn">{escape(pin.get("name") or "-")}{badge}</div>'
        f"{net_html}"
        f"</div>"
    )


def _boxed(table_html: str) -> str:
    """窄屏时表格横向滚动（.tbl-box）；桌面 ≥900px 时恢复 visible，表头
    sticky 才相对视口吸顶。overflow 容器里的 sticky 只相对容器生效，
    纵向不滚的容器等于没吸。"""
    return f'<div class="tbl-box">{table_html}</div>'

def _as_count(value: Any) -> int:
    """summary 里的计数按整数展示；None / 非数字按缺数据处理，不猜测。"""
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _ratio(numerator: Any, denominator: Any) -> str:
    """预算类比例：分母缺了或为 0 时显示 n/a，不抛 ZeroDivisionError。"""
    high = _as_count(denominator)
    if high == 0:
        return "n/a"
    low = _as_count(numerator)
    return f"{low / high:.0%}"


def _stat(value: Any, label: str, kind: str = "") -> str:
    cls = f"stat {kind}".strip()
    return f'<div class="{cls}"><b>{escape(str(value))}</b><span>{escape(label)}</span></div>'


def _budget_kpi_cards(summary: dict[str, Any], unresolved_count: int) -> str:
    """顶部引脚预算 KPI：只看 summary，复用现有 .stat 样式，不碰原有数字卡。"""
    assignable = _as_count(summary.get("assignablePins"))
    spare = _as_count(summary.get("sparePins"))
    total = assignable + spare
    unresolved = _as_count(summary.get("unresolved", unresolved_count))
    return (
        _stat(f"{assignable}/{total}", "IO 使用率（已分配脚/总可用脚）")
        + _stat(_ratio(spare, total), "保留脚占比（空闲脚/总可用脚）")
        + _stat(unresolved, "未解析（unresolved）", "warn" if unresolved else "")
    )


def _conflict_rows(conflicts: list[dict[str, Any]]) -> str:
    if not conflicts:
        return '<p class="empty-note">没有差异。</p>'
    rows = []
    for c in conflicts:
        sev = c.get("severity") or "info"
        loc = f'{c.get("file") or "-"}:{c.get("line") or "-"}'
        key = " ".join(str(c.get(k) or "") for k in ("code", "macro", "message", "file")).lower()
        rows.append(
            f"<tr data-k=\"{escape(key)}\">"
            f'<td class="sev-{escape(sev)}">{escape(sev.upper())}</td>'
            f'<td><code>{escape(c.get("code") or "-")}</code></td>'
            f'<td><code>{escape(c.get("macro") or "-")}</code></td>'
            f"<td>{escape(c.get('message') or '')}"
            + (f'<br><span class="empty-note">修法：{escape(c.get("fix") or "")}</span>' if c.get("fix") else "")
            + f"</td><td><code>{escape(loc)}</code></td></tr>"
        )
    return _boxed(
        "<table><thead><tr><th>级别</th><th>代码</th><th>宏</th><th>说明</th><th>位置</th></tr></thead>"
        "<tbody>" + "".join(rows) + "</tbody></table>"
    )


def _change_rows(changes: list[dict[str, Any]]) -> str:
    if not changes:
        return ""
    rows = []
    for c in changes:
        where = c.get("designator") or "-"
        if c.get("pin") and c.get("pin") != "-":
            where += "." + str(c.get("pin"))
        key = " ".join(str(c.get(k) or "") for k in ("code", "old", "new", "message")).lower()
        rows.append(
            f"<tr data-k=\"{escape(where)} {escape(key)}\">"
            f'<td><code>{escape(c.get("code") or "-")}</code></td>'
            f"<td><code>{escape(where)}</code></td>"
            f'<td>{escape(c.get("old") or "-")}</td>'
            f'<td>{escape(c.get("new") or "-")}</td>'
            f'<td>{escape(c.get("message") or "")}</td>'
            "</tr>"
        )
    return _boxed(
        "<table><thead><tr><th>类型</th><th>位置</th><th>原来</th><th>现在</th><th>说明</th></tr></thead>"
        "<tbody>" + "".join(rows) + "</tbody></table>"
    )


_NEW_VALUE = re.compile(r"^\s*#\s*define\s+[A-Za-z_]\w*[ \t]+(\S+)")


def _impact_rows(impacts: list[dict[str, Any]], firmware_scanned: bool | None = True) -> str:
    """「这次改版要改哪几行」——impact 报告的主表。

    每条变更挂一到多个宏：现在写的是什么、应该改成什么。应改成优先取补丁新行里的值，
    那是固件该写的脚名/编号；没有补丁时退回冲突自带的 expected（同样不是物理脚号）。
    """
    rows = []
    for item in impacts:
        change = item.get("change") or {}
        where = str(change.get("designator") or "-")
        if change.get("pin") and change.get("pin") != "-":
            where += "." + str(change.get("pin"))
        patches = {p.get("macro"): p for p in (item.get("patches") or []) if p.get("macro")}
        conflicts = item.get("conflicts") or []
        if not conflicts:
            if firmware_scanned is False:
                tail = "固件侧没核对，这条变更影响哪些宏还不知道"
            elif firmware_scanned is None:
                tail = "没有给固件，这条变更影响哪些宏没有比对"
            else:
                tail = "固件里没有宏指向这条变更"
            rows.append(
            f"<tr data-k=\"{escape(where)} {escape(str(change.get('message') or '')).lower()}\">"
                f'<td><code>{escape(where)}</code></td>'
                f'<td colspan=3 class="mute">{escape(change.get("message") or "")}；{escape(tail)}</td>'
                "<td></td>"
                "</tr>"
            )
            continue
        for c in conflicts:
            macro = c.get("macro") or "-"
            patch = patches.get(macro)
            new_val = ""
            if patch:
                m = _NEW_VALUE.match(patch.get("new") or "")
                new_val = m.group(1) if m else ""
            if not new_val:
                new_val = c.get("expected") or ""
            ikey = " ".join(str(c.get(k) or "") for k in ("macro", "firmwarePin", "code")).lower()
            rows.append(
            f"<tr data-k=\"{escape(where)} {escape(ikey)}\">"
                f'<td><code>{escape(where)}</code></td>'
                f"<td><code>{escape(macro)}</code></td>"
                f'<td><code>{escape(c.get("firmwarePin") or "-")}</code></td>'
                f'<td><code class="ok">{escape(new_val or "-")}</code></td>'
                f'<td><code>{escape(c.get("code") or "-")}</code></td>'
                "</tr>"
            )
    if not rows:
        return ""
    return (
        "<h2>受影响的宏</h2>"
        + _boxed(
        "<table><thead><tr><th>变更位置</th><th>宏</th><th>现在写的是</th>"
        "<th>应改成</th><th>冲突</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table>")
    )


def render_html(
    contract: dict[str, Any],
    *,
    title: str = "引脚契约看板",
    rules_sha: str = "-",
    version: str = "-",
    conflicts: list[dict[str, Any]] | None = None,
    changes: list[dict[str, Any]] | None = None,
    impacts: list[dict[str, Any]] | None = None,
    old_conflicts: list[dict[str, Any]] | None = None,
    diff_view: bool = False,
    firmware: str | None = None,
    firmware_scanned: bool | None = None,
    firmware_note: str | None = None,
) -> str:
    """把 gen --json 的契约渲染成一页 HTML。conflicts/changes 有就一起画。"""
    src = contract.get("source") or {}
    summary = contract.get("summary") or {}
    controllers = contract.get("controllers") or []
    signals = contract.get("signals") or []
    issues = contract.get("issues") or []
    unresolved = contract.get("unresolved") or []

    # 这一页到底核对过固件没有：True 已核对 / False 给了但没扫成 / None 没给。
    # 三种状态在数字卡上必须长得不一样，否则「0 条冲突」会被读出两种意思。
    conflicts_given = conflicts is not None
    checked = firmware_scanned is True
    conflicts = list(conflicts or [])
    impacts = list(impacts or [])
    old_conflicts = list(old_conflicts or [])
    # 有 impacts 就说明这是改版页（gen / check 不会传），标签随之换口径。
    diff_view = bool(diff_view or impacts)
    n_err = sum(1 for c in conflicts if c.get("severity") == "error")
    n_warn = sum(1 for c in conflicts if c.get("severity") == "warn")

    parts: list[str] = []
    parts.append("<!doctype html><html lang=zh-CN><head><meta charset=utf-8>")
    parts.append('<meta name="viewport" content="width=device-width,initial-scale=1">')
    parts.append(f"<title>{escape(title)}</title><style>{_CSS}</style></head><body><div class=wrap>")
    parts.append(f"<h1>{escape(title)}</h1>")
    sub = "工程 {} · 图页 {} · 生成于 {}".format(
        src.get("project") or "-", src.get("page") or "-", contract.get("generatedAt") or "-"
    )
    parts.append(f'<p class="sub">{escape(sub)}</p>')
    if firmware:
        parts.append(f'<p class="sub">固件：{escape(str(firmware))}</p>')
    if firmware_scanned is False:
        # 看板上最危险的一件事：这一页看着全绿，其实固件侧一条都没读。
        note = f"（{escape(firmware_note)}）" if firmware_note else ""
        parts.append(
            '<p class="alert">固件没有扫成功，这一页只覆盖图侧变更；'
            f'固件侧的冲突一条都没核对。{note}</p>'
        )
    elif firmware_scanned is None and conflicts_given:
        # 没接固件也不能让 0 冒充"查过了"。这一条比红字轻，但必须说。
        parts.append(
            '<p class="note">这一页没有接固件：冲突一栏未核对，'
            "不能当成「没有冲突」。</p>"
        )

    # 筛选框：一个输入框过滤下方所有卡片与表格行。print 时 CSS 隐藏它，
    # 纸上不需要交互。JS 是固定的几行原生代码，不拼任何外部数据，无注入面。
    parts.append(
        '<div class="filter"><input id="pc-filter" type="search" autocomplete="off" '
        'placeholder="筛选：脚名 / 网络 / 宏，如 LED、GND、PA5"></div>'
    )
    parts.append('<p class="empty-note" id="pc-nohit" hidden>没有匹配的条目。</p>')
    parts.append('<div class="kpi">')
    parts.append('<h2>引脚预算 KPI</h2>')
    parts.append('<div class="stats">')
    parts.append(_budget_kpi_cards(summary, len(unresolved)))
    parts.append('</div>')
    parts.append('</div>')
    parts.append('<div class="stats">')
    parts.append(_stat(summary.get("controllers", len(controllers)), "主控"))
    parts.append(_stat(summary.get("assignablePins", 0), "可分配脚"))
    parts.append(_stat(summary.get("signals", len(signals)), "已接信号"))
    parts.append(_stat(summary.get("sparePins", 0), "空闲脚"))
    parts.append(_stat(len(unresolved), "未解析", "warn" if unresolved else ""))
    # 改版页上这两张卡只算"这次新冒出来的"，标签就得说明白，否则
    # 绿色的 0 会被读成"整块板干净"，而下面还列着改版前的老账。
    err_label = "新增冲突（error）" if diff_view else "固件冲突（error）"
    warn_label = "新增冲突（warn）" if diff_view else "固件冲突（warn）"
    if conflicts_given and checked:
        parts.append(_stat(n_err, err_label, "bad" if n_err else "ok"))
        parts.append(_stat(n_warn, warn_label, "warn" if n_warn else ""))
    elif conflicts_given and conflicts:
        # 固件侧没核对，但这些冲突是真的有。数字要印——不印就跟下面列着的表
        # 自相矛盾；标签按来源分流：PCB 对账与契约规则都不是固件冲突。
        srcs: dict[str, int] = {}
        for c in conflicts:
            src = conflict_source(c["code"])
            srcs[src] = srcs.get(src, 0) + 1
        if len(srcs) == 1:
            label = {"pcb": "图板冲突", "contract": "契约冲突"}.get(next(iter(srcs)), "冲突")
        else:
            label = "冲突"
        parts.append(_stat(n_err, label + "（error）", "bad" if n_err else "ok"))
        parts.append(_stat(n_warn, label + "（warn）", "warn" if n_warn else ""))
    elif conflicts_given:
        # 没核对、也确实一条都没有：这时候印 0 会被读成"查过、干净"。
        parts.append(_stat("未核对", err_label, "muted"))
        parts.append(_stat("未核对", warn_label, "muted"))
    # 上面两张卡只算"这次改版新冒出来的"。改版前就有的那些如果只写在
    # 下面表格里，卡上的绿色 0 还是会被读成"一整块板都干净"。
    if old_conflicts:
        parts.append(_stat(len(old_conflicts), "改版前已有", "warn"))
    parts.append("</div>")

    present: list[str] = []
    for ctrl in controllers:
        for pin in ctrl.get("pins") or []:
            role = pin.get("role") or "unknown"
            if role not in present:
                present.append(role)
    if present:
        parts.append('<div class="legend">')
        for role in present:
            fg, bg = _role_style(role)
            label = _ROLE_LABEL.get(role, role)
            parts.append(
            f'<span><i class="pin-role-{escape(role)}"></i>'
                f'<span style="color:var(--mute)">{escape(label)}</span></span>'
            )
        parts.append("</div>")

    for ctrl in controllers:
        name = ctrl.get("name") or "-"
        parts.append(
            f'<h2>{escape(ctrl.get("designator") or "-")} · {escape(name)}'
            f' <span class="sub">{escape(ctrl.get("footprint") or "")}</span></h2>'
        )
        parts.append('<div class="pins">')
        for pin in ctrl.get("pins") or []:
            parts.append(_pin_card(pin))
        parts.append("</div>")

    parts.append("<h2>信号</h2>")
    if signals:
        rows = []
        for s in signals:
            eps = ", ".join(
                f'{e.get("designator")}.{e.get("pin")}' for e in (s.get("controllers") or [])
            ) or "-"
            key = " ".join(str(s.get(k) or "") for k in ("net", "direction")).lower() + " " + eps.lower()
            rows.append(
                f"<tr data-k=\"{escape(key)}\">"
                f'<td><code>{escape(s.get("net") or "-")}</code></td>'
                f'<td>{escape(s.get("direction") or "-")}</td>'
                f"<td><code>{escape(eps)}</code></td></tr>"
            )
        parts.append(
            _boxed(
            "<table><thead><tr><th>网络</th><th>方向</th><th>主控脚</th></tr></thead><tbody>"
            + "".join(rows) + "</tbody></table>")
        )
    else:
        parts.append('<p class="empty-note">没有任何信号接到主控。</p>')

    if impacts:
        parts.append(_impact_rows(impacts, firmware_scanned))
    if conflicts:
        parts.append("<h2>固件 ↔ 原理图 差异</h2>")
        parts.append(_conflict_rows(conflicts))
    if old_conflicts:
        parts.append("<h2>改版前就有的冲突（与本次改动无关）</h2>")
        parts.append(_conflict_rows(old_conflicts))
    if changes:
        parts.append("<h2>改版变更</h2>")
        parts.append(_change_rows(changes))
    elif changes is not None:
        parts.append("<h2>改版变更</h2>")
        parts.append('<p class="empty-note">两份快照完全一致。</p>')

    if issues or unresolved:
        parts.append("<h2>待处理</h2>")
        if issues:
            rows = [
                "<tr data-k=\"{}\"><td>{}</td><td><code>{}</code></td><td>{}</td></tr>".format(
                    escape(" ".join(str(i.get(k) or "") for k in ("severity", "code", "message")).lower()),
                    escape(i.get("severity") or "-"), escape(i.get("code") or "-"),
                    escape(i.get("message") or ""))
                for i in issues
            ]
            parts.append(
                _boxed(
                "<table><thead><tr><th>级别</th><th>代码</th><th>说明</th></tr></thead><tbody>"
                + "".join(rows) + "</tbody></table>")
            )
        if unresolved:
            parts.append("<details><summary>未解析的器件 / 引脚（{}）</summary><pre><code>{}</code></pre></details>".format(
                len(unresolved), escape(_json_ish(unresolved))))

    parts.append(
        "<script>(function(){var f=document.getElementById('pc-filter');if(!f)return;"
        "f.addEventListener('input',function(){var q=f.value.trim().toLowerCase(),hits=0;"
        "document.querySelectorAll('[data-k]').forEach(function(el){"
        "var on=!q||el.getAttribute('data-k').indexOf(q)>=0;el.hidden=!on;if(on)hits++;});"
        "var n=document.getElementById('pc-nohit');if(n)n.hidden=!(q&&hits===0);});})()</script>"
    )
    parts.append(
        "<footer>pincontract {} · 规则表 sha256 {} · 本页自包含，无外部依赖</footer>".format(
            escape(version), escape(rules_sha))
    )
    parts.append("</div></body></html>")
    return "".join(parts)


def _json_ish(obj: Any) -> str:
    import json

    try:
        return json.dumps(obj, ensure_ascii=False, indent=2)
    except (TypeError, ValueError):
        return str(obj)