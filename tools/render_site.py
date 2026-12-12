"""从真产物生成在线演示页的两个表格块。

数据来源是两条命令的真实输出，不手写、不猜：
    out/selfcheck.md      <- python -m pincontract selfcheck --with-tests -o out/selfcheck.md
    docs/AI-EVIDENCE.md   <- python -m pincontract evidence -o docs/AI-EVIDENCE.md

用法：
    python tools/render_site.py            # 就地更新 index.html
    python tools/render_site.py --check    # 只校验，页面与产物不一致就退出码 1（CI 用）
"""

from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "index.html"
SC_MD = ROOT / "out" / "selfcheck.md"
EV_MD = ROOT / "docs" / "AI-EVIDENCE.md"
TICK = chr(96)


def _cells(line: str) -> list[str]:
    """拆 Markdown 表格行，尊重竖线转义。"""
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|"):
        body = body[:-1]
    out: list[str] = []
    buf: list[str] = []
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == chr(92) and i + 1 < len(body) and body[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "|":
            out.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    out.append("".join(buf).strip())
    return out


def _rows(md: str, pattern: str) -> list[list[str]]:
    rows = []
    for line in md.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = _cells(s)
        if cells and re.fullmatch(pattern, cells[0]):
            rows.append(cells)
    return rows


def _meta(md: str) -> dict[str, str]:
    got: dict[str, str] = {}
    for line in md.splitlines():
        m = re.match(r"^- ([^：]+)：(.*)$", line.strip())
        if m:
            got[m.group(1)] = m.group(2)
    return got


def _strip_ticks(s: str) -> str:
    s = s.strip()
    if len(s) >= 2 and s.startswith(TICK) and s.endswith(TICK):
        return s[1:-1]
    return s


def _esc(s: str) -> str:
    return html.escape(_strip_ticks(s), quote=False)


def _md_inline(s: str) -> str:
    """把 Markdown 行内的反引号代码转成 code 标签，其余部分转义。"""
    parts = s.split(TICK)
    out = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append("<code>" + html.escape(part, quote=False) + "</code>")
        else:
            out.append(html.escape(part, quote=False))
    return "".join(out)


def render_selfcheck(md: str) -> tuple[str, str]:
    meta = _meta(md)
    rows = _rows(md, r"V[0-9][0-9]|T[0-9][0-9]")
    ok = sum(1 for r in rows if r[-1].startswith("✅"))
    total = len(rows)
    badge = str(ok) + " / " + str(total) + " 通过"
    body_text = (
        "数据来自 " + TICK + "out/selfcheck.md" + TICK + " 真实产物：命令 "
        + TICK + "python -m pincontract selfcheck --with-tests -o out/selfcheck.md" + TICK
        + "，" + _esc(meta.get("时间", "未知时间")) + " 跑出，总计 "
        + _esc(meta.get("总计", str(total) + " 项")).replace("**", "")
        + "。每条都用子进程真跑，不读预设结果。"
    )
    head = '<p class="src">' + _md_inline(body_text) + "</p>"
    lines = [
        '<div class="tbl-box">',
        "  <table>",
        "    <thead><tr><th>#</th><th>验收项</th><th>对应</th><th>期望</th><th>实测</th><th>结果</th></tr></thead>",
        "    <tbody>",
    ]
    for r in rows:
        rid, title, goal, expect, actual, res = (r + [""] * 6)[:6]
        lines.append(
            '      <tr><td class="id">' + _esc(rid) + "</td><td>" + _esc(title)
            + "</td><td>" + _esc(goal) + "</td><td>" + _esc(expect)
            + "</td><td>" + _esc(actual) + '</td><td class="res">'
            + html.escape(res) + "</td></tr>"
        )
    lines += ["    </tbody>", "  </table>", "</div>"]
    return badge, head + chr(10) + chr(10).join(lines)


def render_evidence(md: str) -> tuple[str, str]:
    meta = _meta(md)
    rows = _rows(md, r"E[0-9][0-9]")
    ok = sum(1 for r in rows if r[-1].startswith("✅"))
    total = len(rows)
    badge = str(ok) + " / " + str(total) + " 兑现"
    body_text = (
        "逐条对照报名时提交的项目目标 " + TICK + "docs/goal-v2.txt" + TICK
        + "，逐字引用原文。复现：" + TICK
        + "python -m pincontract evidence -o docs/AI-EVIDENCE.md" + TICK
        + "，" + _esc(meta.get("生成时间", "未知时间")) + " 跑出，判定 "
        + _esc(meta.get("判定", "")).replace("**", "") + "。"
    )
    head = '<p class="src">' + _md_inline(body_text) + "</p>"
    lines = [
        '<div class="tbl-box">',
        '  <table class="fixed">',
        '    <colgroup><col style="width:5%"><col style="width:8%"><col style="width:31%">',
        '<col style="width:17%"><col style="width:19%"><col style="width:15%"><col style="width:5%"></colgroup>',
        "    <thead><tr><th>#</th><th>章节</th><th>立项目标（逐字引用）</th><th>实现位置</th><th>复跑命令</th><th>真跑证据</th><th>判定</th></tr></thead>",
        "    <tbody>",
    ]
    for r in rows:
        rid, section, quote, impl, cmd, ev, res = (r + [""] * 7)[:7]
        lines.append(
            '      <tr><td class="id">' + _esc(rid) + '</td><td class="sec">' + _esc(section)
            + '</td><td class="quote">' + _esc(quote) + '</td><td class="impl">' + _esc(impl)
            + '</td><td class="cmd">' + _esc(cmd) + '</td><td class="ev">' + _esc(ev)
            + '</td><td class="res">' + html.escape(res) + "</td></tr>"
        )
    lines += ["    </tbody>", "  </table>", "</div>"]
    return badge, head + chr(10) + chr(10).join(lines)


def _inject(page: str, name: str, body: str, badge: str, badge_id: str) -> str:
    start = "<!-- " + name + ":START"
    end = "<!-- " + name + ":END"
    i = page.find(start)
    j = page.find(end)
    if i < 0 or j < 0:
        raise SystemExit("index.html 缺少 " + name + " 标记区")
    line_end = page.find(chr(10), i)
    if line_end < 0:
        raise SystemExit(name + " 起始标记未换行")
    page = re.sub(
        '(<span class="badge ok" id="' + re.escape(badge_id) + '">)[^<]*(</span>)',
        lambda m: m.group(1) + html.escape(badge) + m.group(2),
        page, count=1,
    )
    head = page[:line_end + 1]
    tail = page[j:]
    indented = chr(10).join(
        ("    " + ln) if ln.strip() else ln for ln in body.split(chr(10))
    )
    return head + indented + chr(10) + "    " + tail



TIME_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}Z?)?"
)


def normalize(text: str) -> str:
    """比对前把日期时间抹平：产物每跑一次时间就变，不该让 CI 误报。"""
    return TIME_RE.sub("<TIME>", text)


def build() -> str:
    if not SC_MD.is_file():
        raise SystemExit("缺 " + str(SC_MD) + "：先跑 selfcheck")
    if not EV_MD.is_file():
        raise SystemExit("缺 " + str(EV_MD) + "：先跑 evidence")
    page = SITE.read_text(encoding="utf-8")
    sc_badge, sc_body = render_selfcheck(SC_MD.read_text(encoding="utf-8"))
    ev_badge, ev_body = render_evidence(EV_MD.read_text(encoding="utf-8"))
    page = _inject(page, "SELFCHECK", sc_body, sc_badge, "sc-badge")
    page = _inject(page, "EVIDENCE", ev_body, ev_badge, "ev-badge")
    return page


def main() -> int:
    ap = argparse.ArgumentParser(description="从 selfcheck / evidence 真产物生成在线演示页表格")
    ap.add_argument("--check", action="store_true", help="只校验页面是否与产物一致，不写文件")
    args = ap.parse_args()
    new = build()
    old = SITE.read_text(encoding="utf-8")
    if args.check:
        if normalize(new) != normalize(old):
            print("index.html 与真产物不一致：跑 python tools/render_site.py 重新生成", file=sys.stderr)
            return 1
        print("index.html 与产物一致")
        return 0
    if new == old:
        print("index.html 已是最新，无需改动")
        return 0
    # 显式 LF：Windows 上 write_text 默认写 CRLF，一次重生成就是整文件 diff，
    # 评审看不出真改了什么，CI 的 git diff --exit-code 也会误报。
    SITE.write_text(new, encoding="utf-8", newline="\n")
    print("index.html 已更新")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
