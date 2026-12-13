"""Snapshot history: each capture records a hash + summary; pincontract history shows evolution.

Unlike diff (content difference between two snapshots), history records which snapshots were
captured and in what order. Same snapshot captured twice is recorded once (dedup by sha256).
Archiving failure only warns; it never destroys an already-written snapshot.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .ingest import _as_flag

DEFAULT_DIR = ".pincontract"
LOG_NAME = "history.jsonl"


def _body(doc: Any) -> dict[str, Any]:
    if isinstance(doc, dict) and isinstance(doc.get("result"), dict):
        return doc["result"]
    return doc if isinstance(doc, dict) else {}


def log_path(directory: "os.PathLike[str] | str" = DEFAULT_DIR) -> Path:
    return Path(directory) / LOG_NAME


def file_sha256(path: "os.PathLike[str] | str") -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def make_entry(snapshot_path: "os.PathLike[str] | str", doc: Any) -> dict[str, Any]:
    body = _body(doc)
    snap = Path(snapshot_path)
    return {
        "ts": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "sha256": file_sha256(snap),
        "snapshot": str(snap),
        "project": body.get("project") or "-",
        "page": body.get("page") or "-",
        "components": len(body.get("components") or []),
        "nets": len(body.get("nets") or []),
        "netlistAvailable": body.get("netlistAvailable"),
        "pcb": bool(body.get("pcb")),
    }


def archive(
    snapshot_path: "os.PathLike[str] | str",
    doc: Any,
    directory: "os.PathLike[str] | str" = DEFAULT_DIR,
) -> bool:
    """Archive one entry. True=newly written, False=duplicate sha."""
    entry = make_entry(snapshot_path, doc)
    dest = log_path(directory)
    seen: set[str] = set()
    if dest.exists():
        for line in dest.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                seen.add(json.loads(line).get("sha256", ""))
            except (ValueError, AttributeError):
                pass
    if entry["sha256"] in seen:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return True


def load(directory: "os.PathLike[str] | str" = DEFAULT_DIR) -> list[dict[str, Any]]:
    dest = log_path(directory)
    if not dest.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in dest.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            if isinstance(item, dict):
                out.append(item)
        except ValueError:
            continue
    return out


def render_markdown(entries: list[dict[str, Any]], directory: "os.PathLike[str] | str" = DEFAULT_DIR) -> str:
    tick = chr(96)
    lines = ["# Snapshot history", ""]
    if not entries:
        lines += ["No snapshots recorded yet. Run:", "",
                  tick + "python -m pincontract capture --project YOUR_PROJECT --out snapshot.json" + tick, ""]
        return "\n".join(lines)
    lines += ["%d entries, log: %s (time order, dedup by sha256)." % (len(entries), log_path(directory)), ""]
    lines += ["| # | time | sha256(8) | project | page | parts | nets | netlist | snapshot |",
              "|---|---|---|---|---|---|---|---|---|"]
    def cell(value):
        # 项目名/页名来自真实快照，可能带竖线；不转义会把 Markdown 表格撑错列。
        return str(value if value not in (None, "") else "-").replace("|", "\\|")

    for i, e in enumerate(entries, 1):
        # 字符串 "false" 是 truthy，直接 if 会显示成 yes；用 ingest 的 _as_flag 统一判定
        _flag = _as_flag(e.get("netlistAvailable"))
        net = "yes" if _flag is True else ("no" if _flag is False else "?")
        lines.append("| %d | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            i, cell(e.get("ts")), cell(str(e.get("sha256", ""))[:8]), cell(e.get("project")),
            cell(e.get("page")), cell(e.get("components")), cell(e.get("nets")), net,
            cell(e.get("snapshot"))))
    lines += ["", "Same snapshot captured twice is recorded once; to compare two snapshots use "
              + tick + "pincontract diff old.json new.json" + tick + ".", ""]
    return "\n".join(lines)