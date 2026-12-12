"""把 check 差异报告贴成 PR 评论 / Job Summary，评委能直接看到差异证据。

三条输出通道，按环境自动降级，本地裸跑也能用：
1. GITHUB_STEP_SUMMARY 存在 → 追加 Job Summary（Actions 页可读）
2. GITHUB_TOKEN + PR 号   → 评论到 PR（已有 pincontract-bot 评论则原地更新）
3. 都没有                 → 打到 stdout

跑法（CI 内）：python tools/ci_comment.py --report pin-conflicts.json
跑法（本地）：python tools/ci_comment.py --report pin-conflicts.json --pr 7
退出码永远 0：评论失败不该把一个已经完成 check 的 job 弄红。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

BOT_MARK = "<!-- pincontract-bot -->"


def render_markdown(report: dict) -> str:
    s = report.get("summary", {})
    conflicts = report.get("conflicts", [])
    lines = [
        BOT_MARK,
        "# pincontract 差异报告",
        "",
        f"扫描宏 **{s.get('macros', '?')}** 个；错误 **{s.get('errors', 0)}**，"
        f"警告 {s.get('warnings', 0)}，提示 {s.get('info', 0)}。"
        + ("（本次未做 PCB 对账，快照没带 pcb 块）" if not report.get("pcbChecked") else ""),
        "",
    ]
    if not conflicts:
        lines.append("✅ 固件宏与原理图对得上，没有差异。")
    else:
        lines += [
            "| 级别 | 代码 | 位置 | 说明 |",
            "|---|---|---|---|",
        ]
        def _cell(v) -> str:
            # 网络名/说明里带竖线会把 Markdown 表格撑错列（审计实测）
            return str(v).replace("|", "\\|")

        for c in conflicts:
            loc = f"{Path(c['file']).name}:{c['line']}" if c.get("file") else "-"
            lines.append(
                f"| {_cell(c['severity'])} | {_cell(c['code'])} | {_cell(loc)} | {_cell(c['message'])} |"
            )
        lines.append("")
        lines.append("_修法见完整报告或 README 案例 C2。_")
    return "\n".join(lines) + "\n"


def pr_number_from_env(ref: str | None) -> int | None:
    if not ref:
        return None
    if ref.startswith("refs/pull/"):
        try:
            return int(ref.split("/")[2])
        except (IndexError, ValueError):
            return None
    return None


def upsert_pr_comment(token: str, repo: str, pr: int, body: str) -> None:
    """已有 bot 评论就 PATCH，否则 POST。直接用 REST API，不依赖 gh CLI。"""
    import urllib.request

    def api(url: str, method: str, payload: dict | None = None):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
        })
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())

    comments = api(f"https://api.github.com/repos/{repo}/issues/{pr}/comments?per_page=100", "GET")
    existing = next((c for c in comments if BOT_MARK in (c.get("body") or "")), None)
    if existing:
        api(f"https://api.github.com/repos/{repo}/issues/comments/{existing['id']}", "PATCH", {"body": body})
    else:
        api(f"https://api.github.com/repos/{repo}/issues/{pr}/comments", "POST", {"body": body})


def main() -> int:
    ap = argparse.ArgumentParser(description="把差异报告贴到 PR 评论 / Job Summary")
    ap.add_argument("--report", required=True, help="check --json 的报告文件")
    ap.add_argument("--pr", type=int, help="PR 号；省略时从 GITHUB_REF 提取")
    ap.add_argument("--repo", help="覆盖 GITHUB_REPOSITORY（本地测试用）")
    ap.add_argument("--stdout", action="store_true", help="强制打到 stdout（不写 summary 不评论）")
    args = ap.parse_args()

    body = render_markdown(json.loads(Path(args.report).read_text(encoding="utf-8")))

    posted = []
    if not args.stdout:
        summary = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary:
            with open(summary, "a", encoding="utf-8") as fh:
                fh.write(body)
            posted.append("job-summary")
        token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
        repo = args.repo or os.environ.get("GITHUB_REPOSITORY")
        pr = args.pr or pr_number_from_env(os.environ.get("GITHUB_REF"))
        if token and repo and pr:
            # 评论失败不该把已经完成 check 的 job 弄红（docstring 的承诺），
            # 但也不能静默：429/403/网络抖动都打到 stderr，让人知道没发出去。
            try:
                upsert_pr_comment(token, repo, pr, body)
                posted.append(f"pr-comment#{pr}")
            except Exception as exc:  # noqa: BLE001 - 任何失败都只警告
                print(f"警告：PR 评论没发出去（{type(exc).__name__}: {exc}），差异内容见上面的输出",
                      file=sys.stderr)

    sys.stdout.write(body)
    if posted:
        print(f"已发布到：{'、'.join(posted)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
